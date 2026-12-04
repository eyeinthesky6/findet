#!/usr/bin/env python3
"""Trace original case records through declared cross-system relationships."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any

from case_manager import CaseError, append_journal_entry, check_safe_private_dir, require_case_task
from finmath import FinDataError, atomic_write_text, load_records, make_citation, protect_inputs, read_text_auto, sha256_file, workspace_output_path
from security_guard import validate_safe_input_file

KINDS = {"obligation", "approval", "delivery", "cash_out", "cash_in", "adjustment", "control", "record"}
CARDINALITIES = {"one_to_one", "one_to_many", "many_to_one"}
EMPTY_KEYS = {"", "-", "n/a", "na", "none", "null", "unknown"}


def _value(row: dict[str, Any], key: str) -> str:
    return str(row[key]).strip() if key and row.get(key) is not None else ""


def _key(row: dict[str, Any], field: str) -> str:
    value = _value(row, field)
    return "" if value.casefold() in EMPTY_KEYS else value


def _objects(value: Any, label: str, *, empty: bool = False) -> list[dict[str, Any]]:
    if not isinstance(value, list) or (not value and not empty) or any(not isinstance(item, dict) for item in value):
        raise FinDataError(f"{label} requires an array of objects.")
    return value


def _read_stage(
    spec: dict[str, Any], entity: str, registered: dict[str, dict[str, Any]], inputs: set[Path],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    stage_id = _value(spec, "id")
    id_field = _value(spec, "id_field")
    entity_field = _value(spec, "entity_field")
    if not stage_id or "/" in stage_id or not id_field or spec.get("kind") not in KINDS:
        raise FinDataError("Each stage needs an ID without slashes, a record ID field and a supported kind.")
    evidence_id = _value(spec, "evidence_id")
    stage = {"id": stage_id, "label": _value(spec, "label") or stage_id, "kind": spec["kind"],
             "evidence_id": evidence_id, "state": "missing evidence", "usable_rows": 0}
    if evidence_id not in registered:
        return stage, {}
    evidence = registered[evidence_id]
    path = Path(evidence["resolved_path"])
    inputs.add(path)
    stage.update(owner=evidence.get("source_owner", ""), independence=evidence.get("independence", ""))
    if stage["kind"] in {"cash_out", "cash_in"}:
        stage["movement_evidence"] = (
            "independent financial record" if stage["independence"] == "independent_financial"
            else "needs independent confirmation"
        )
    try:
        if path.resolve(strict=True) != path:
            raise FinDataError("The registered source path has changed.")
        validate_safe_input_file(path, error_cls=FinDataError)
        if sha256_file(path) != evidence["sha256"]:
            raise FinDataError("The registered source has changed.")
        rows = load_records(path, use_mapped_provenance=False)
        if sha256_file(path) != evidence["sha256"]:
            raise FinDataError("The registered source changed during the read.")
    except (FinDataError, OSError, ValueError, TypeError) as exc:
        stage.update(state="source unavailable", detail=str(exc))
        return stage, {}
    scoped = [row for row in rows if not entity_field or _value(row, entity_field) == entity]
    counts = Counter(_key(row, id_field) for row in scoped)
    valid = {
        key: row for row in scoped if (key := _key(row, id_field)) and counts[key] == 1
    }
    stage.update(
        state="read" if valid else "no usable rows", scoped_rows=len(scoped), usable_rows=len(valid),
        unusable_id_rows=len(scoped) - len(valid), rows_outside_scope=len(rows) - len(scoped),
    )
    return stage, valid


def _link_stage_records(
    rule: dict[str, Any], stages: dict[str, dict[str, Any]], tables: dict[str, dict[str, dict[str, Any]]],
) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    near, far = _value(rule, "from"), _value(rule, "to")
    if near not in stages or far not in stages or near == far:
        raise FinDataError("A link must connect two distinct stages in the same flow.")
    cardinality, keys = rule.get("cardinality"), rule.get("keys")
    if cardinality not in CARDINALITIES or not isinstance(keys, dict) or not keys or any(
        not isinstance(left, str) or not isinstance(right, str) or not left.strip() or not right.strip()
        for left, right in keys.items()
    ):
        raise FinDataError("A link needs column mappings in keys and an explicit one-to-one or split cardinality.")
    left_currency, right_currency = (_value(stages[which], "currency_field") for which in (near, far))
    currency_check = bool(left_currency and right_currency)
    pairs = [pair for pair in keys.items() if not currency_check or pair != (left_currency, right_currency)]
    if currency_check:
        pairs.append((left_currency, right_currency))

    indexes: list[dict[tuple[str, ...], list[str]]] = []
    blanks: list[list[str]] = []
    for side, stage in enumerate((near, far)):
        index: dict[tuple[str, ...], list[str]] = defaultdict(list)
        blank = []
        for record, row in tables[stage].items():
            match = [_key(row, pair[side]) for pair in pairs]
            if currency_check:
                match[-1] = match[-1].upper()
            if all(match):
                index[tuple(match)].append(record)
            else:
                blank.append(record)
        indexes.append(index)
        blanks.append(blank)

    left, right = indexes
    matched: list[tuple[str, str]] = []
    ambiguous_left, ambiguous_right = [], []
    for key in sorted(left.keys() & right.keys()):
        left_ids, right_ids = left[key], right[key]
        if (cardinality != "many_to_one" and len(left_ids) > 1) or (cardinality != "one_to_many" and len(right_ids) > 1):
            ambiguous_left.extend(left_ids)
            ambiguous_right.extend(right_ids)
        else:
            matched.extend((a, b) for a in left_ids for b in right_ids)
    unmatched_left = sorted(record for key in left.keys() - right.keys() for record in left[key])
    unmatched_right = sorted(record for key in right.keys() - left.keys() for record in right[key])
    gap = bool(unmatched_left or unmatched_right or ambiguous_left or ambiguous_right or any(blanks)
               or any(stages[stage].get("unusable_id_rows") for stage in (near, far)))
    source_ready = all(stages[stage]["state"] == "read" for stage in (near, far))
    status = "linked" if source_ready and not gap else "partial" if source_ready else "needs evidence"
    link = {
        "from": near, "to": far, "relationship": _value(rule, "relationship") or "references",
        "question": _value(rule, "question"), "status": status, "matches": len(matched),
        "keys": keys, "cardinality": cardinality, "currency_checked": currency_check,
    }
    if currency_check:
        right_contracts = {key[:-1] for key in right}
        link["currency_mismatch_from"] = sum(
            len(left[key]) for key in left.keys() - right.keys() if key[:-1] in right_contracts
        )
    for label, ids, stage in (
        ("unmatched_from", unmatched_left, near), ("unmatched_to", unmatched_right, far),
        ("ambiguous_from", ambiguous_left, near), ("ambiguous_to", ambiguous_right, far),
        ("blank_from", blanks[0], near), ("blank_to", blanks[1], far),
    ):
        link[label] = {"count": len(ids), "examples": [
            {"record": record, "citation": make_citation(tables[stage][record])} for record in sorted(ids)[:3]
        ]}
    return link, matched


def build_money_map(
    model: dict[str, Any], registered: dict[str, dict[str, Any]], selected_trace: str = "",
) -> tuple[dict[str, Any], set[Path]]:
    flows = _objects(model.get("flows"), "Money map flows")
    used: set[Path] = set()
    result: dict[str, Any] = {"flows": []}
    seen: set[str] = set()
    trace_parts = selected_trace.split("/", 2) if selected_trace else []
    if selected_trace and (len(trace_parts) != 3 or not all(trace_parts)):
        raise FinDataError("Use a trace selector of flow/stage/record.")
    for flow in flows:
        specs = flow.get("trace_stages")
        if specs is None:
            continue
        flow_id, entity = _value(flow, "id"), _value(flow, "entity_id")
        if not flow_id or "/" in flow_id or not entity or flow_id in seen:
            raise FinDataError("Every traced flow needs a unique ID without slashes and a company or entity scope.")
        seen.add(flow_id)
        tables: dict[str, dict[str, dict[str, Any]]] = {}
        stages: dict[str, dict[str, Any]] = {}
        for spec in _objects(specs, "Trace stages"):
            stage, table = _read_stage(spec, entity, registered, used)
            sid = stage["id"]
            if sid in stages:
                raise FinDataError(f"Repeated trace stage {sid} in {flow_id}.")
            stages[sid] = {**stage, **{field: _value(spec, field) for field in ("amount_field", "currency_field", "date_field")}}
            tables[sid] = table
        links = []
        graph: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        trace_edges = []
        for rule in _objects(flow.get("trace_links", []), "Trace links", empty=True):
            link, pairs = _link_stage_records(rule, stages, tables)
            links.append(link)
            if trace_parts and trace_parts[0] == flow_id:
                for a, b in pairs:
                    x, y = (link["from"], a), (link["to"], b)
                    graph[x].add(y)
                    graph[y].add(x)
                    trace_edges.append((x, y, link["relationship"]))
        result["flows"].append({
            "id": flow_id, "entity_id": entity, "scope": _value(flow, "scope"),
            "stages": list(stages.values()), "links": links,
        })
        if trace_parts and trace_parts[0] == flow_id:
            result["trace"] = _trace_records(trace_parts[1], trace_parts[2], stages, tables, graph, trace_edges)
    if not result["flows"]:
        raise FinDataError("Add trace_stages to at least one existing business flow.")
    if selected_trace and "trace" not in result:
        raise FinDataError("The selected trace flow is missing.")
    return result, used


def _trace_records(
    stage: str, record: str, stages: dict[str, dict[str, Any]], tables: dict[str, dict[str, dict[str, Any]]],
    graph: dict[tuple[str, str], set[tuple[str, str]]],
    edges: list[tuple[tuple[str, str], tuple[str, str], str]],
) -> dict[str, Any]:
    if record not in tables.get(stage, {}):
        return {"stage": stage, "record": record, "state": "needs evidence", "records": [], "links": [],
                "detail": "The selected ID is missing or is not unique in the supplied stage records."}
    start = (stage, record)
    visited = {start}
    pending = deque([start])
    while pending:
        for node in graph.get(pending.popleft(), set()) - visited:
            visited.add(node)
            pending.append(node)
    records = []
    for name, key in sorted(visited):
        row = tables[name][key]
        records.append({
            "stage": name, "record": key, "kind": stages[name]["kind"], "citation": make_citation(row),
            "independence": stages[name].get("independence", ""),
            **{field: _value(row, stages[name][f"{field}_field"]) for field in ("amount", "currency", "date")},
        })
    connections = [
        {"from": {"stage": x[0], "record": x[1]}, "to": {"stage": y[0], "record": y[1]}, "relationship": relation}
        for x, y, relation in edges if x in visited and y in visited
    ]
    return {"stage": stage, "record": record, "state": "traced", "records": records, "links": connections}


def render_mermaid(money_map: dict[str, Any]) -> str:
    """Render a compact stage map with anonymized records and no source file contents."""
    def label(value: str) -> str:
        return "".join(char if char.isalnum() or char in " ._-()/" else " " for char in value)[:90].strip()

    lines = ["flowchart LR"]
    for flow_num, flow in enumerate(money_map["flows"]):
        lines.append(f'  subgraph f{flow_num}["{label(flow["id"])}"]')
        ids = {}
        for stage_num, stage in enumerate(flow["stages"]):
            node = f"n{flow_num}_{stage_num}"
            ids[stage["id"]] = node
            qualifier = " verify movement" if stage.get("movement_evidence") == "needs independent confirmation" else ""
            lines.append(f'    {node}["{label(stage["label"])} ({stage["usable_rows"]}){qualifier}"]')
        for link in flow["links"]:
            arrow = "-->" if link["status"] == "linked" else "-.->"
            lines.append(
                f'    {ids[link["from"]]} {arrow}|{label(link["relationship"])} / {link["status"]}| {ids[link["to"]]}'
            )
        lines.append("  end")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--case-dir", required=True)
    parser.add_argument("--task-id", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--mermaid-out", default="")
    parser.add_argument("--trace", default="", help="Search both directions from flow/stage/record.")
    parser.add_argument("--allow-non-private-dir", action="store_true")
    args = parser.parse_args()
    try:
        case = Path(args.case_dir).expanduser().resolve()
        task = require_case_task(case, args.task_id)
        manifest_path = case / "evidence-manifest.json"
        model_path = Path(args.model).expanduser().resolve()
        manifest = json.loads(read_text_auto(manifest_path)[0])
        model = json.loads(read_text_auto(model_path)[0])
        if not isinstance(model, dict):
            raise FinDataError("The business model must be a JSON object.")
        result, inputs = build_money_map(model, {ev["evidence_id"]: ev for ev in manifest["evidence"]}, args.trace)
        artifacts = [
            workspace_output_path(value, case) if value else None for value in (args.out, args.mermaid_out)
        ]
        out, diagram = artifacts
        sources = {model_path, manifest_path, *inputs}
        original_paths = {Path(entry["resolved_path"]) for entry in manifest["evidence"]}
        allowed = (case / "working").resolve()
        if out and diagram:
            protect_inputs(out, [diagram])
        for path in artifacts:
            if path is not None:
                if not path.resolve().is_relative_to(allowed):
                    raise FinDataError("Save the money map and diagram under the case working directory.")
                protect_inputs(path, sources | original_paths)
                check_safe_private_dir(path.parent, allow_non_private=args.allow_non_private_dir)
        serialized = json.dumps(result, indent=2, ensure_ascii=True) + "\n"
        if out:
            atomic_write_text(out, serialized)
        mermaid = ""
        if diagram:
            mermaid = render_mermaid(result)
            atomic_write_text(diagram, mermaid)
        links = [link for flow in result["flows"] for link in flow["links"]]
        gaps = sum(link["status"] != "linked" for link in links) + sum(
            stage["state"] != "read" or bool(stage.get("unusable_id_rows"))
            or stage.get("movement_evidence") == "needs independent confirmation"
            for flow in result["flows"] for stage in flow["stages"]
        )
        append_journal_entry(case, {
            "action": "verify_money-map", **({"task_id": task} if task else {}), "tool": "money_map.py",
            "inputs": sorted(map(str, sources)),
            "outputs": {
                "findings_count": 0, "coverage_limitations_count": gaps,
                "scope_counts": {"flows_mapped": len(result["flows"]), "links_reviewed": len(links)},
                "out_file": str(out) if out else None,
                "out_sha256": hashlib.sha256(serialized.encode("utf-8")).hexdigest() if out else None,
                "mermaid_file": str(diagram) if diagram else None,
                "mermaid_sha256": hashlib.sha256(mermaid.encode("utf-8")).hexdigest() if diagram else None,
            },
            "summary": f"Reviewed {len(links)} record links across {len(result['flows'])} money flows.",
        })
    except (CaseError, FinDataError, OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2
    print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
