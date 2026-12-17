"""Preview dated statement rows and create a checked, resumable owner answer."""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import case_manager as cases
from discover import _small_table
from finmath import FinDataError, atomic_write_bytes, configured_workspace, sha256_file, workspace_status, workspace_write_path
from finance_decisions import FinanceDecisions
from jurisdictions import normalize_review_scope
from state_store import DB_FILENAME, FinDetStateStore, stable_hash
from review_report import _SCALE_FACTORS, review_case_deliverables
from statement_claims import (Comparison, checked_components, comparisons, component_line, confirmed_columns,
                              read_comparisons, read_statement_headers, statement_headers_supported)
from workspace_memory import case_directory, owner_answer_path, record_case as record_workspace_memory


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, help="Authorized statement folder or CSV/TSV")
    source.add_argument("--bind-case", type=Path, help="Link a saved statement to a confirmed company without recreating it.")
    source.add_argument("--prepare-case", type=Path, help="Prepare or revise a private follow-up from a checked answer.")
    parser.add_argument("--company-id")
    parser.add_argument("--confirmed-columns", help="JSON mapping from exact source headers to confirmed statement meanings for one file.")
    parser.add_argument("--entity-id")
    parser.add_argument("--jurisdiction")
    parser.add_argument("--registration-id")
    parser.add_argument("--store-dir", type=Path)
    parser.add_argument("--business", help="Confirm the business name printed in the statement.")
    parser.add_argument("--offset", type=int, default=0, help="Skip this many comparisons in the preview")
    parser.add_argument("--brief", action="store_true", help="Read-only preview of up to eight comparisons.")
    parser.add_argument("--pick", nargs="+", help="Comparison IDs from preview, in owner priority order")
    parser.add_argument("--bridge", help="Check a reported flow ID against signed cumulative differences.")
    parser.add_argument("--bridge-case", type=Path, help="Save the reconciled lines through the existing case review.")
    parser.add_argument("--flow", action="append", nargs=2, metavar=("CUMULATIVE_ROW", "EARLIER_ROW"),
                        help="Confirmed additive measure, using two file:row locators from the same start date. Repeat per component.")
    parser.add_argument("--request", help="Original user question, required to create the case")
    parser.add_argument("--challenge", help="A competing explanation to investigate.")
    parser.add_argument("--verify", help="How to test the recommendation against later evidence.")
    parser.add_argument("--draft", help="Agent-written internal conversation or request, saved as unsent text.")
    parser.add_argument("--action", help="Agent recommendation and uncertainty, without numbers")
    return parser


def _resolve_company_store(workspace: Path, company_id: str, store_dir: Path | None,
                           *, create: bool = True) -> Path | None:
    known = {workspace / c["store"] for c in case_directory(workspace, company_id) if c.get("store")}
    if len(known) > 1 and not store_dir:
        raise FinDataError("Select the existing company store with --store-dir.")
    if store_dir is not None:
        store = workspace_write_path(store_dir, within=workspace)
        if known and store not in known:
            raise FinDataError("Use the existing company store to keep its financial history together.")
        return store
    if known:
        return workspace_write_path(next(iter(known)), within=workspace)
    return workspace_write_path(workspace / "findet-store", within=workspace) if create else None


def _saved_statement_mappings(workspace: Path | None, company_id: str | None,
                              store_dir: Path | None) -> list[dict[str, str]]:
    if not workspace or not company_id:
        return []
    store = _resolve_company_store(workspace, company_id, store_dir, create=False)
    if store is None or not (store / DB_FILENAME).is_file():
        return []
    rows = FinDetStateStore(store, read_only=True).get_semantic_mappings(
        company_id, mapping_kind="column_map", confirmed_only=True,
    )
    saved: list[dict[str, str]] = []
    for row in rows:
        cfg = row.get("mapping")
        if not isinstance(cfg, dict):
            continue
        stmt_cols = cfg.get("statement_columns")
        if isinstance(stmt_cols, dict) and stmt_cols and all(
            isinstance(k, str) and isinstance(v, str) for k, v in stmt_cols.items()
        ):
            mapping = dict(stmt_cols)
            if mapping not in saved:
                saved.append(mapping)
    return saved


def _match_saved_mapping(path: Path, saved_maps: list[dict[str, str]],
                         headers: list[str]) -> dict[str, str] | None:
    if not headers or statement_headers_supported(headers) or len(set(headers)) != len(headers) or not saved_maps:
        return None
    header_set = set(headers)
    matches = [
        m for m in saved_maps
        if set(m) <= header_set and statement_headers_supported([m.get(h, h) for h in headers])
    ]
    if len(matches) > 1:
        raise FinDataError(f"Multiple saved column mappings match {path.name}. Pass --confirmed-columns explicitly.")
    return matches[0] if matches else None


def _persist_statement_mappings(store: FinDetStateStore, company_id: str,
                                mappings: dict[str, dict[str, str]]) -> None:
    for source_path, stmt_map in mappings.items():
        if not isinstance(stmt_map, dict) or not stmt_map:
            continue
        store.upsert_semantic_mapping(
            company_id=company_id,
            mapping_kind="column_map",
            scope_key="statement:" + stable_hash(sorted(stmt_map.items()))[:16],
            mapping={
                "columns": {target: original for original, target in stmt_map.items()},
                "statement_columns": stmt_map,
            },
            source_status="user_confirmed",
            provenance=source_path,
        )


def _scan_statements(
    folder: Path,
    mapping: dict[str, str] | None = None,
    saved_mappings: list[dict[str, str]] | None = None,
) -> tuple[dict[str, Comparison], list[str], dict[str, dict[str, str]], dict[str, list[str]]]:
    if not folder.exists() or folder.is_symlink():
        raise FinDataError("Select an existing source file or folder directly.")
    if mapping is not None and not folder.is_file():
        raise FinDataError("Confirm the columns of one statement file at a time.")
    items = sorted(folder.iterdir()) if folder.is_dir() else [folder]
    choices: dict[str, Comparison] = {}
    omitted: list[str] = []
    applied_mappings: dict[str, dict[str, str]] = {}
    unmapped_headers: dict[str, list[str]] = {}
    for file in items:
        if (not _small_table(file) or file.suffix.lower() not in {".csv", ".tsv"}
                or not re.fullmatch(r"[\w.-]+", file.name, re.ASCII)):
            omitted.append(file.name)
            continue
        headers = read_statement_headers(file)
        file_mapping = mapping if mapping is not None else _match_saved_mapping(file, saved_mappings or [], headers)
        if file_mapping is not None:
            applied_mappings[str(file.resolve())] = file_mapping
        locators, rows = read_comparisons(file, _SCALE_FACTORS, file_mapping)
        facts = comparisons(rows)
        if not facts or locators - {ref for fact in facts for ref in fact.refs}:
            omitted.append(file.name)
        if not rows and file_mapping is None and headers and not statement_headers_supported(headers):
            unmapped_headers[file.name] = [str(h)[:80] for h in headers[:30]]
        for fact in facts:
            key = fact.key()
            if key in choices:
                raise FinDataError("Comparison IDs conflict. Select a narrower source.")
            choices[key] = fact
    return choices, omitted, applied_mappings, unmapped_headers


def preview(folder: Path, mapping: dict[str, str] | None = None) -> tuple[dict[str, Comparison], list[str]]:
    choices, omitted, _, _ = _scan_statements(folder, mapping)
    return choices, omitted


def reconcile_flows(folder: Path, control: Comparison, flows: list[list[str]]) -> dict[str, Any]:
    """Test an agent-selected additive decomposition in both years. Never infer metric additivity."""
    if not folder.is_dir() or not flows or len(flows) > 40 or len(control.refs) != 1:
        raise FinDataError("Choose a folder, one directly reported control and up to 40 confirmed flow pairs.")
    rows: dict[str, list[Comparison]] = {}
    hashes = {}

    for ref in [*control.refs, *(ref for pair in flows for ref in pair)]:
        name, _, number = ref.rpartition(":")
        if not re.fullmatch(r"[\w.-]+", name, re.ASCII) or not number.isdigit():
            raise FinDataError("Use original file:row references in this folder.")
        if name not in hashes:
            path = folder / name
            if not _small_table(path):
                raise FinDataError("Use supported original local statement tables.")
            hashes[name] = sha256_file(path)
            for row in read_comparisons(path, _SCALE_FACTORS)[1]:
                rows.setdefault(row.refs[0], []).append(row)
    if control not in rows.get(control.refs[0], []):
        raise FinDataError("The control changed. Refresh the preview.")
    scope = (control.company, control.scope, control.unit)
    parts, gap, old_gap = checked_components(control, rows, flows)
    if any(sha256_file(folder / name) != digest for name, digest in hashes.items()):
        raise FinDataError("Source changed during the calculation. Refresh the preview.")
    return {"status": "reconciled" if gap == old_gap == 0 else "unexplained_difference",
            "scope": scope, "control": control.line(), "components": parts, "source_hashes": hashes,
            "unexplained_current": str(gap), "unexplained_prior": str(old_gap),
            "limit": "Arithmetic only. Confirm compatible definitions, signed additive rows and no overlapping subtotals."}


def _save_bridge(case: Path, folder: Path, control: Comparison, result: dict[str, Any], action: str) -> dict[str, Any]:
    root = configured_workspace()
    if not root or result["status"] != "reconciled":
        raise FinDataError("Use an authorized workspace and reconcile both periods before saving the comparison.")
    case = workspace_write_path(case, within=root)
    cases._ensure_case_exists(case)
    manifest = cases.read_json(case / "evidence-manifest.json")
    meta = manifest["case_meta"]
    company = " ".join(filter(None, (control.company, control.scope)))
    if (meta["business"] != company or not manifest.get("statement_proposal")
            or manifest["statement_proposal"]["end"] != control.end
            or manifest["statement_proposal"]["currency"] != control.currency):
        raise FinDataError("Use the existing statement case for this exact company, period end and currency.")
    registered = {(Path(ev["resolved_path"]), ev["sha256"]) for ev in manifest["evidence"]}
    if any(((folder / name).resolve(), digest) not in registered for name, digest in result["source_hashes"].items()):
        raise FinDataError("Register each original in the case before saving a reconciliation.")
    if not action.strip() or re.search(r"[\d%]", action):
        raise FinDataError("Provide a qualitative next action. The original rows supply the numbers.")
    cases._check_non_accusatory(action, "action")
    lines = [action.strip(), "", company, "", control.line(),
             *(component_line(control, p) for p in result["components"]), "", result["limit"]]
    answer = "\n".join(lines)
    name = "working/bridge-" + stable_hash(lines)[:24] + ".txt"
    path = workspace_write_path(case / name, within=case / "working")
    content = (answer + "\n").encode()
    if path != case / name or (path.exists() and (path.stat().st_nlink != 1 or path.read_bytes() != content)):
        raise FinDataError("Keep the earlier edited answer. Select a new revision.")
    if not path.exists():
        atomic_write_bytes(path, content)
    inputs = [str((folder / filename).resolve()) for filename in result["source_hashes"]]
    cases.append_journal_entry(case, {"action": "analysis", "tool": "statement_review.py", "inputs": inputs,
                                      "reviewed_evidence": {ev["evidence_id"]: ev["sha256"] for ev in manifest["evidence"]
                                                            if ev["resolved_path"] in inputs},
                                      "summary": "Reconciled signed interim components in both periods.",
                                      "components": result["components"], "control": control.line()})
    checked = review_case_deliverables(case_dir=case, finish=True, summary_file=name)
    return {**result, "passed": checked["passed"], "checked": checked["checked"],
            **({"answer": answer, "owner_file": checked["owner_file"], "warnings": checked["warnings"]}
               if checked["passed"] else {"errors": checked["errors"]})}


def _proposal(case: Path, args: argparse.Namespace) -> dict[str, Any]:
    """Recover the recommendation only from the reviewed answer and unchanged statement rows."""
    workspace = configured_workspace()
    if not workspace:
        raise FinDataError("Select the private workspace first.")
    case = workspace_write_path(case, within=workspace)
    cases._ensure_case_exists(case)
    proposal_entry = None
    with cases.dir_lock(case):
        manifest = cases.read_json(case / "evidence-manifest.json")
        meta = manifest["case_meta"]
        if not manifest.get("statement_review") and meta["objective"] != "Check selected year-on-year movements":
            raise FinDataError("Select an existing statement comparison case.")
        journal = cases._read_jsonl(case / "investigation-log.jsonl")
        original = manifest.get("statement_proposal", {}).get("answer_sha256")
        receipt = next((r for r in reversed(journal) if r.get("owner_file") and r.get("passed")
                        and (not original or r.get("owner_sha256") == original)), None)
        if not receipt:
            raise FinDataError("Finish the statement review before linking a decision.")
        answer = workspace_write_path(owner_answer_path(case, receipt), within=case / "reports")
        if sha256_file(answer) != receipt["owner_sha256"] or answer.stat().st_nlink != 1:
            raise FinDataError("The reviewed answer changed. Review it again.")
        lines = answer.read_text(encoding="utf-8").strip().rsplit("\n\n", 2)
        if len(lines) != 3 or meta["business"] != lines[1]:
            raise FinDataError("Check the original business and reviewed comparison lines.")
        action, business, detail = lines
        if args.business and args.business.strip() != business:
            raise FinDataError("Confirm the exact business on the statement.")
        mappings = confirmed_columns(manifest, journal)
        facts = {}
        for entry in manifest["evidence"]:
            path = Path(entry["resolved_path"])
            if not _small_table(path) or sha256_file(path) != entry["sha256"]:
                raise FinDataError("A statement changed. Recheck the comparison before linking.")
            mapping = mappings.get(str(path))
            for pair in comparisons(read_comparisons(path, _SCALE_FACTORS, mapping)[1]):
                facts[pair.line()] = pair
        if not detail or any(line not in facts for line in detail.splitlines()):
            raise FinDataError("The selected comparisons no longer match their sources.")
        chosen = [facts[line] for line in detail.splitlines()]
        first = chosen[0]
        key = "review/statement/" + stable_hash(sorted((r.metric, r.window) for r in chosen))[:20]
        proposal = {"key": key, "action": action, "end": first.end, "currency": first.currency,
                    "answer_sha256": receipt["owner_sha256"], "status": "unbound",
                    "request_ref": "INP-001", "sources": [ev["evidence_id"] for ev in manifest["evidence"]],
                    "intervals": sorted({r.window for r in chosen})}
        review = {"question": meta["concern"], "next_check": action, "request_ref": "INP-001",
                  **(manifest.get("statement_review") or {})}
        if args.prepare_case:
            current = manifest.get("statement_proposal") or {}
            if current.get("answer_sha256") != receipt["owner_sha256"]:
                raise FinDataError("The original proposal and checked answer must match before drafting.")
            return current
        if not args.company_id:
            if manifest.get("company_id"):
                raise FinDataError("Supply the original company binding to retry.")
            manifest["statement_proposal"] = proposal
            cases.atomic_write_json(case / "evidence-manifest.json", manifest)
            proposal_entry = cases._append_jsonl(case / "investigation-log.jsonl", {
                "action": "analysis", "tool": "statement_review.py", "objectives": {"statement": review},
                "status": "unbound", "summary": "Saved the proposed next investigation with its owner question."})
    if proposal_entry is not None:
        record_workspace_memory(case, manifest, [proposal_entry])
        return proposal
    store = _resolve_company_store(workspace, args.company_id, args.store_dir, create=True)
    if store is None:
        raise FinDataError("Select a valid company store.")
    scope = normalize_review_scope({"entity_id": args.entity_id, "jurisdiction": args.jurisdiction,
                                    "period": first.end[:7], "currency": first.currency,
                                    **({"registration_id": args.registration_id} if args.registration_id else {})})
    if not args.company_id.strip() or args.company_id.strip() != args.company_id:
        raise FinDataError("Use a stable, confirmed company identifier.")
    with cases.dir_lock(case):
        if cases.read_json(case / "evidence-manifest.json") != manifest:
            raise FinDataError("Case changed while binding. Inspect the current evidence.")
        if manifest.get("company_id") and (manifest["company_id"] != args.company_id or
                manifest.get("store_dir") != str(store) or meta.get("review_scope") != scope):
            raise FinDataError("This review already belongs to another company or scope.")
        existing = manifest.get("statement_proposal", {})
        if not isinstance(existing, dict):
            raise FinDataError("Recover the saved statement proposal before linking a decision.")
        if existing.get("status") == "linked":
            if existing.get("answer_sha256") != proposal["answer_sha256"]:
                raise FinDataError("The linked recommendation changed. Review the original decision first.")
            return existing
        meta.update(period=scope["period"], review_scope=scope, statement_end=first.end)
        proposal["status"] = "linking"
        manifest.update(company_id=args.company_id, store_dir=str(store), statement_proposal=proposal)
        cases.atomic_write_json(case / "evidence-manifest.json", manifest)
    cases.sync_case_to_state_store(case, preserve_existing_company=True)
    register = FinanceDecisions(case)
    citations = register.evidence([ev["evidence_id"] for ev in manifest["evidence"]])
    decision = register.store.propose_finance_followup(
        company_id=register.company, case_id=manifest["case_id"], scope=scope, key=key,
        title="Review " + ", ".join(dict.fromkeys(r.metric for r in chosen))[:150],
        action=action, owner="CFO", due="", citations=citations, confidence="assumption", carry_open=False)
    if manifest.get("statement_columns"):
        _persist_statement_mappings(register.store, register.company, manifest["statement_columns"])
    with cases.dir_lock(case):
        if cases.read_json(case / "evidence-manifest.json") != manifest:
            raise FinDataError("Check the saved decision before retrying. The case has changed.")
        proposal.update(status="linked", decision_id=decision)
        cases.atomic_write_json(case / "evidence-manifest.json", manifest)
    cases.append_journal_entry(case, {"action": "analysis", "tool": "statement_review.py", "status": "linked",
                                      "objectives": {"statement": {**review, "decision_id": decision}},
                                      "summary": "Linked the statement recommendation to the company decision register.",
                                      "decision_id": decision})
    record_workspace_memory(case, manifest)
    return proposal


def _draft(case: Path, args: argparse.Namespace, proposal: dict[str, Any]) -> dict[str, Any]:
    """Preserve the agent's words separately from the checked figures and any approval."""
    root = configured_workspace()
    if not root:
        raise FinDataError("Use the case's authorized workspace.")
    case = workspace_write_path(case, within=root)
    with cases.dir_lock(case):
        manifest = cases.read_json(case / "evidence-manifest.json")
        if proposal != manifest.get("statement_proposal") or any(
            row["integrity"] != "ok" for row in cases._verify_evidence_integrity(manifest)
        ):
            raise FinDataError("The proposal or evidence changed. Review the sources before drafting.")
        review = manifest.get("statement_review", {})
        lines = ["Internal draft · unsent", manifest["case_meta"]["business"], "", args.draft.strip()]
        for key, label in (("challenge", "Alternative explanation"), ("verify", "How to check the outcome")):
            if value := getattr(args, key) or review.get(key):
                lines.extend(["", label, value])
        content = ("\n".join(lines) + "\n").encode()
        name = "follow-up-" + stable_hash([proposal["answer_sha256"], lines])[:24] + ".txt"
        path = workspace_write_path(case / "working" / name, within=case / "working")
        if path != case / "working" / name or (path.exists() and (path.stat().st_nlink != 1 or path.read_bytes() != content)):
            raise FinDataError("Preserve the edited draft and save a different version.")
        if not path.exists():
            atomic_write_bytes(path, content)
        link = {"file": name, "sha256": sha256_file(path), "answer_sha256": proposal["answer_sha256"],
                "evidence": {item["evidence_id"]: item["sha256"] for item in manifest["evidence"]}}
        entry = None
        if manifest.get("statement_draft") != link:
            manifest["statement_draft"] = link
            cases.atomic_write_json(case / "evidence-manifest.json", manifest)
            entry = cases._append_jsonl(case / "investigation-log.jsonl", {
                "action": "prepare_brief", "tool": "statement_review.py",
                "summary": "Saved an unsent internal follow-up.", "status": "draft",
                "outputs": {"out_file": str(path), "out_sha256": link["sha256"]}})
    if entry:
        record_workspace_memory(case, manifest, [entry])
    return {"status": "unsent", "file": str(path)}


def save(args: argparse.Namespace, choices: dict[str, Comparison],
         applied_mappings: dict[str, dict[str, str]] | None = None) -> dict[str, Any]:
    workspace = configured_workspace()
    if not workspace:
        raise FinDataError("Set FINDET_WORKSPACE to the absolute private workspace before saving.")
    ids = [token for group in args.pick for token in group.split(",")]
    if not ids or len(set(ids)) != len(ids) or any(key not in choices for key in ids):
        raise FinDataError("Use distinct IDs from the current preview. Recheck the inputs if they changed.")
    selected = [choices[key] for key in ids]
    if len({(r.company, r.scope, r.end, r.currency) for r in selected}) != 1:
        raise FinDataError("Select one company, consolidation scope, period end and currency.")
    if not args.request or not args.request.strip() or not args.action or not args.action.strip():
        raise FinDataError("Include --request and --action when selecting comparisons.")
    if re.search(r"[\d%]", args.action):
        raise FinDataError("Keep the recommendation qualitative. The selected comparisons supply the figures.")
    first = selected[0]
    business = " ".join(filter(None, (first.company, first.scope)))
    if args.business and args.business.strip() != business:
        raise FinDataError("Confirm the exact business on the statement.")
    answer = "\n\n".join((args.action.strip(), business, "\n".join(r.line() for r in selected)))
    if len(answer.encode()) > 32768:
        raise FinDataError("Choose fewer comparisons for the first answer.")
    root = args.input.resolve()
    folder = root if root.is_dir() else root.parent
    used_mappings: dict[str, dict[str, str]] = {}
    if applied_mappings:
        for source in dict.fromkeys(r.refs[0].rsplit(":", 1)[0] for r in selected):
            resolved = str((folder / source).resolve())
            if resolved in applied_mappings:
                used_mappings[resolved] = applied_mappings[resolved]
    elif args.confirmed_columns:
        used_mappings[str(root)] = json.loads(args.confirmed_columns)
    identity = sorted(ids)
    if used_mappings:
        payload: Any = (next(iter(used_mappings.values())) if len(used_mappings) == 1
                        else [v for _, v in sorted(used_mappings.items())])
        identity.append(stable_hash(payload))
    case_id = f"statements-{first.end}-{stable_hash(identity)[:20]}"
    case = workspace_write_path(workspace / "findet-cases" / case_id, within=workspace)
    for key in ids:
        legacy = case.parent / f"statements-{first.end}-{key}"
        if (legacy / "evidence-manifest.json").is_file():
            raise FinDataError(f"Resume the earlier statement case {legacy} before starting an overlapping review.")
    if case.exists():
        raise FinDataError(f"Case already exists. Resume {case} and review the saved evidence.")
    parser = cases.build_parser()

    def command(verb: str, *options: str) -> argparse.Namespace:
        return parser.parse_args([verb, "--case-dir", str(case), *options])

    cases.cmd_init(command("init", "--case-id", case_id, "--title", "Statement comparison",
                           "--period", first.end, "--business", business, "--concern", args.request,
                           "--objective", args.request, "--authorized-root", str(root)))
    evidence = []
    for source, digest in dict.fromkeys((r.refs[0].rsplit(":", 1)[0], r.digest) for r in selected):
        entry = cases.cmd_add_evidence(command("add-evidence", "--file", str(folder / source),
                                               "--source-owner", first.company, "--period", first.end,
                                               "--independence", "unverified",
                                               "--description", "Selected statement rows, including comparative periods"))
        if entry["sha256"] != digest:
            raise FinDataError("Statement changed during registration. Inspect the case before continuing.")
        evidence.extend(["--reviewed-evidence", entry["evidence_id"]])
    with cases.dir_lock(case):
        manifest = cases.read_json(case / "evidence-manifest.json")
        manifest["statement_review"] = {"version": 1, **{k: getattr(args, k) for k in ("challenge", "verify") if getattr(args, k)}}
        if used_mappings:
            manifest["statement_columns"] = used_mappings
        cases.atomic_write_json(case / "evidence-manifest.json", manifest)
    if used_mappings:
        cases.append_journal_entry(case, {"action": "map_table", "tool": "statement_review.py",
                                          "summary": "Applied confirmed labels to the original statement.",
                                          "statement_columns": manifest["statement_columns"]})
    cases.cmd_upsert_task(command("upsert-task", "--id", "T-1", "--title", "Compare selected statement rows",
                                  "--status", "done", "--request-ref", "INP-001", *evidence,
                                  "--outcome", "Compared original period columns and units at "
                                  + ", ".join(dict.fromkeys(ref for r in selected for ref in r.refs))))
    atomic_write_bytes(case / "working" / "answer.txt", (answer + "\n").encode())
    result = review_case_deliverables(case_dir=case, finish=True, summary_file="working/answer.txt")
    if not result["passed"]:
        return {"passed": False, "case_dir": str(case), "errors": result["errors"]}
    proposal = _proposal(case, args)
    return {"passed": True, "case_dir": str(case), "checked": result["checked"], "proposal": proposal,
            **({"draft": _draft(case, args, proposal)} if args.draft else {}),
            "owner_file": result["owner_file"], "answer": answer, "warnings": result["warnings"]}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.brief and (not args.input or args.bridge is not None or args.bridge_case or args.flow
                           or args.pick or args.request or args.draft or args.action or args.bind_case):
            raise FinDataError("Use --brief for a read-only statement preview. Omit it when saving or reconciling.")
        if args.bridge is not None or args.flow or args.bridge_case:
            if (not args.input or not args.bridge or not args.flow or args.pick or args.confirmed_columns
                    or args.draft or args.company_id or bool(args.action) != bool(args.bridge_case)):
                raise FinDataError("Use --input with --bridge and --flow separately from a case save.")
            control = preview(args.input)[0].get(args.bridge)
            if not control:
                raise FinDataError("Select the reported control ID from the current preview.")
            result = reconcile_flows(args.input, control, args.flow)
            if args.bridge_case:
                result = _save_bridge(args.bridge_case, args.input, control, result, args.action)
            print(json.dumps(result))
            return 0 if result.get("passed", True) else 1
        for field in ("draft", "challenge", "verify"):
            if (value := getattr(args, field)) is not None:
                if not value.strip() or len(value) > 4000 or any(ord(c) < 32 and c not in "\n\r\t" for c in value):
                    raise FinDataError("Supply a short, plain-text follow-up.")
                cases._check_non_accusatory(value, field)
        if args.prepare_case:
            if not args.draft or any((args.company_id, args.store_dir, args.entity_id, args.jurisdiction,
                                      args.registration_id, args.pick, args.confirmed_columns)):
                raise FinDataError("Use --prepare-case with --draft. Company binding is separate.")
            proposal = _proposal(args.prepare_case, args)
            print(json.dumps({"draft": _draft(args.prepare_case, args, proposal)}))
            return 0
        if args.draft and not args.pick:
            raise FinDataError("Use --draft with a selection or a previously checked case.")
        needs_full_scope = bool(args.pick or args.bind_case or args.entity_id or args.jurisdiction
                                or args.registration_id or (args.store_dir and not args.company_id))
        if (any([args.company_id, args.store_dir, args.entity_id, args.registration_id, args.jurisdiction, args.bind_case])
                and ((needs_full_scope and not all([args.company_id, args.entity_id, args.jurisdiction]))
                     or (args.bind_case and not args.business))):
            raise FinDataError("Confirm company ID, entity and jurisdiction. For an existing case confirm --business too.")
        if args.bind_case:
            if args.confirmed_columns:
                raise FinDataError("An existing review retains its original column meanings.")
            print(json.dumps({"case_dir": str(args.bind_case), "proposal": _proposal(args.bind_case, args)}))
            return 0
        mapping = json.loads(args.confirmed_columns) if args.confirmed_columns else None
        saved_mappings = (_saved_statement_mappings(configured_workspace(), args.company_id, args.store_dir)
                          if mapping is None and args.company_id else [])
        choices, omitted, applied_mappings, unmapped_headers = _scan_statements(args.input, mapping, saved_mappings)
        if args.pick:
            result = save(args, choices, applied_mappings)
        else:
            start = max(0, args.offset)
            limit = 8 if args.brief else 60
            page = list(choices.items())[start:start + limit]
            no_pairs = ("No supported dated pairs. Confirm non-standard headers with --confirmed-columns, "
                        "or for row-based CSV reports, inspect the full layout and use transaction_review.py --tie "
                        "for signed totals or --roll-forward for cumulative amounts. Otherwise use the normal case workflow.")
            preview_result: dict[str, Any] = {"preview": {k: f"{r.company} {r.scope} | {r.line()}" for k, r in page},
                      "next_offset": start + limit if len(choices) > start + limit else None,
                      "next": "Select a lead and counterpoint. Repeat with --pick ID ID --request QUESTION --action "
                              "RECOMMENDATION. Use qualitative wording. Optional --challenge and --verify capture "
                              "what might change the decision. --draft saves your internal request as unsent text. "
                              "For cumulative periods see --bridge and --flow to reconcile an interim total."
                              if choices else no_pairs}
            if not choices and unmapped_headers:
                preview_result["unmapped_headers"] = dict(list(unmapped_headers.items())[:10])
            if args.brief:
                preview_result["next"] = "Read-only preview. Omit --brief when saving. " + preview_result["next"]
            result = preview_result
        result["workspace"] = workspace_status()
        result["not_fully_compared"] = omitted
        print(json.dumps(result, ensure_ascii=True))
        return 0 if result.get("passed", True) else 1
    except (OSError, ValueError, sqlite3.Error, FinDataError, cases.CaseError) as exc:
        print(json.dumps({"passed": False, "error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
