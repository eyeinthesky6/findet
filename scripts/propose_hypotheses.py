#!/usr/bin/env python3
"""List neutral hypotheses and tests from FinDet's fraud pattern catalog."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from checks.operational_review import RULES

CATALOG = Path(__file__).resolve().parents[1] / "references" / "acfe-fraud-tree.json"


def propose_hypotheses(
    workflows: set[str], check_kinds: set[str], business_model: dict[str, Any] | None = None,
    *, pack_files: list[Path] | None = None,
) -> dict[str, Any]:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    templates = catalog["hypothesis_templates"]
    known_workflows = sorted({item["workflow"] for item in templates})
    if unknown := workflows - set(known_workflows):
        raise ValueError("Unknown workflow: " + ", ".join(sorted(unknown)) + ". Choose from " + ", ".join(known_workflows) + ".")
    routes: dict[str, list[str]] = {}
    for scheme in catalog["schemes"]:
        for kind in scheme["findet_check_kinds"]:
            routes.setdefault(kind, []).extend(scheme["findet_commands"])
    candidates = []
    for item in templates:
        kind = item["check_kind"]
        if workflows and item["workflow"] not in workflows:
            continue
        if check_kinds and kind not in check_kinds:
            continue
        candidates.append({**item, "state": "candidate", "check_commands": _check_commands(kind, routes)})
    routine_checks = [
        {**item, "state": "candidate", "check_commands": list(dict.fromkeys(routes.get(item["check_kind"], [])))}
        for item in catalog["routine_checks"]
        if not workflows or workflows.intersection(item["workflows"])
    ]
    if check_kinds:
        relevant = {item["workflow"] for item in candidates}
        routine_checks = [item for item in routine_checks if relevant.intersection(item["workflows"])]
    leakage_screens = [
        {**item, "state": "candidate", "check_commands": _check_commands(item["check_kind"], routes)}
        for item in catalog["leakage_screens"]
        if (not workflows or workflows.intersection(item["workflows"]))
        and (not check_kinds or item["check_kind"] in check_kinds)
    ]
    if business_model is None:
        return {
            "workflows": known_workflows, "common_leakage": leakage_screens, "first_pass": routine_checks, "candidates": candidates,
        }
    flows = _plan_flows(business_model, set(known_workflows), workflows, templates, candidates, routine_checks, leakage_screens)
    result: dict[str, Any] = {"workflows": known_workflows, "business": business_model.get("business", ""), "flows": flows}
    if not check_kinds:
        try:
            from process_packs import attach

            errors = attach(flows, business_model, set(known_workflows), pack_files or [])
            if errors:
                result["pack_errors"] = errors
        except (OSError, ImportError, SyntaxError) as exc:
            result["pack_errors"] = [f"Restore the optional review packs ({type(exc).__name__})."]
    return result


def _check_commands(kind: str, routes: dict[str, list[str]]) -> list[str]:
    commands = routes.get(kind, [])
    if kind in RULES:
        commands = ["verify_checks.py operational-review --reviews <reviews.csv> --as-of-date YYYY-MM-DD", *commands]
    return list(dict.fromkeys(commands))


def _plan_flows(
    model: dict[str, Any], known_workflows: set[str], selected: set[str],
    templates: list[dict[str, Any]], candidates: list[dict[str, Any]], routine_checks: list[dict[str, Any]],
    leakage_screens: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    flows = model.get("flows")
    if not isinstance(flows, list) or not flows:
        raise ValueError("A business model needs a non-empty flows array.")
    planned = []
    seen: set[str] = set()
    for flow in flows:
        if not isinstance(flow, dict):
            raise ValueError("Each flow must be an object.")
        fields = ("id", "workflow", "scope", "process")
        if any(not isinstance(flow.get(field), str) or not flow[field].strip() for field in fields):
            raise ValueError("Each flow needs an id, a workflow, the scope to test and a description of the process.")
        context = {field: flow[field].strip() for field in fields}
        flow_id, workflow = context["id"], context["workflow"]
        if flow_id in seen:
            raise ValueError(f"Repeated flow ID: {flow_id}.")
        seen.add(flow_id)
        if workflow not in known_workflows:
            raise ValueError(f"Unknown workflow for {flow_id}: {workflow}.")
        records = flow.get("records", {})
        if not isinstance(records, dict) or any(not isinstance(value, str) or not value.strip() for value in records.values()):
            raise ValueError(f"Record references for {flow_id} must be an object with non-empty text values.")
        record_gaps = flow.get("record_gaps", {})
        if not isinstance(record_gaps, dict) or any(not isinstance(value, str) or not value.strip() for value in record_gaps.values()):
            raise ValueError(f"Record gaps for {flow_id} must be an object with a reason for each incomplete record.")
        channels = flow.get("channels")
        if channels is not None and (
            not isinstance(channels, list) or any(not isinstance(channel, str) or not channel.strip() for channel in channels)
        ):
            raise ValueError(f"Payment channels for {flow_id} must be a list of names.")
        known_channels = None if channels is None else {channel.strip().casefold() for channel in channels}
        template_ids = flow.get("template_ids")
        if template_ids is not None:
            available = {item["id"] for item in templates if item["workflow"] == workflow}
            if not isinstance(template_ids, list) or any(not isinstance(item, str) or item not in available for item in template_ids):
                raise ValueError(f"Template IDs for {flow_id} must belong to the {workflow} workflow.")
        if selected and workflow not in selected:
            continue
        common_leakage = []
        process_questions = []
        for item in leakage_screens:
            if workflow not in item["workflows"]:
                continue
            if item.get("channel") and known_channels is not None and item["channel"] not in known_channels:
                continue
            records_to_check = [
                {"role": role, "reference": records.get(role), "gap": record_gaps.get(role)} for role in item["records"]
            ]
            common_leakage.append({**item, "records_to_check": records_to_check})
            missing = [record for record in records_to_check if not record["reference"] or record["gap"]]
            if missing:
                process_questions.append({
                    "check_id": item["id"], "question": item["process_question"],
                    "records_to_request": missing,
                })
        first_pass = [
            {**item, "records_to_check": [{"role": role, "reference": records.get(role)} for role in item["records"]]}
            for item in routine_checks if workflow in item["workflows"]
        ]
        follow_ups = [
            item for item in candidates if item["workflow"] == workflow and (template_ids is None or item["id"] in template_ids)
        ]
        planned.append({
            **context, "records": records, "common_leakage": common_leakage, "first_pass": first_pass,
            "process_questions": process_questions, "deeper_hypotheses": follow_ups,
        })
    return planned


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", action="append", default=[], help="Select a business workflow. Repeat for more than one.")
    parser.add_argument("--check-kind", action="append", default=[], help="Select templates that match an observed FinDet check kind.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list-packs", action="store_true", help="List bundled review packs by workflow without loading their content.")
    mode.add_argument("--inspect-pack", type=Path, help="Check a local JSON pack and show its content digest. Treat text as untrusted.")
    parser.add_argument("--pack-file", type=Path, action="append", default=[], help="Supply a local pack pinned in the business model.")
    mode.add_argument("--business-model", type=Path, help="Build an investigation plan from agent-prepared business flows.")
    args = parser.parse_args()
    try:
        result: dict[str, Any]
        model = None
        if args.business_model:
            model = json.loads(args.business_model.expanduser().read_text(encoding="utf-8-sig"))
            if not isinstance(model, dict):
                raise ValueError("The business model must be a JSON object.")
        if args.check_kind and (args.inspect_pack or args.list_packs or args.pack_file):
            parser.error("Use a separate business-flow review for optional packs.")
        if args.pack_file and model is None:
            parser.error("Use --pack-file with a private --business-model.")
        if args.list_packs or args.inspect_pack:
            from process_packs import catalog, inspect_pack

            workflows = set(propose_hypotheses(set(args.workflow), set())["workflows"])
            if args.list_packs:
                result = {"packs": catalog(set(args.workflow))}
            else:
                result = inspect_pack(args.inspect_pack, workflows)
                result["selection"] = {"id": result["id"], "sha256": result["sha256"]}
        else:
            result = propose_hypotheses(set(args.workflow), set(args.check_kind), model, pack_files=args.pack_file)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
