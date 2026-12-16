"""Preview dated statement rows and create a checked, resumable owner answer."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import case_manager as cases
from discover import _small_table
from finmath import FinDataError, atomic_write_bytes, configured_workspace, workspace_write_path
from review_report import _SCALE_FACTORS, review_case_deliverables
from statement_claims import Comparison, comparisons, read_comparisons


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Authorized statement folder or CSV/TSV")
    parser.add_argument("--offset", type=int, default=0, help="Skip this many comparisons in the preview")
    parser.add_argument("--pick", nargs="+", help="Comparison IDs from preview, in owner priority order")
    parser.add_argument("--request", help="Original user question, required to create the case")
    parser.add_argument("--action", help="Agent recommendation and uncertainty, without numbers")
    return parser


def preview(folder: Path) -> tuple[dict[str, Comparison], list[str]]:
    if not folder.exists() or folder.is_symlink():
        raise FinDataError("Select an existing source file or folder directly.")
    items = sorted(folder.iterdir()) if folder.is_dir() else [folder]
    choices: dict[str, Comparison] = {}
    omitted: list[str] = []
    for file in items:
        if (not _small_table(file) or file.suffix.lower() not in {".csv", ".tsv"}
                or not re.fullmatch(r"[\w.-]+", file.name, re.ASCII)):
            omitted.append(file.name)
            continue
        locators, rows = read_comparisons(file, _SCALE_FACTORS)
        facts = comparisons(rows)
        if not facts or locators - {ref for fact in facts for ref in fact.refs}:
            omitted.append(file.name)
        for fact in facts:
            key = fact.key()
            if key in choices:
                raise FinDataError("Comparison IDs conflict. Select a narrower source.")
            choices[key] = fact
    return choices, omitted


def save(args: argparse.Namespace, choices: dict[str, Comparison]) -> dict[str, Any]:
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
    answer = "\n\n".join((args.action.strip(), business, "\n".join(r.line() for r in selected)))
    if len(answer.encode()) > 32768:
        raise FinDataError("Choose fewer comparisons for the first answer.")
    root = args.input.resolve()
    folder = root if root.is_dir() else root.parent
    case_id = f"statements-{first.end}-{first.key()}"
    case = workspace_write_path(workspace / "findet-cases" / case_id, within=workspace)
    if case.exists():
        raise FinDataError(f"Case already exists. Resume {case} and review the saved evidence.")
    parser = cases.build_parser()

    def command(verb: str, *options: str) -> argparse.Namespace:
        return parser.parse_args([verb, "--case-dir", str(case), *options])

    cases.cmd_init(command("init", "--case-id", case_id, "--title", "Statement comparison",
                           "--period", first.end, "--business", business, "--concern", args.request,
                           "--objective", "Check selected year-on-year movements", "--authorized-root", str(root)))
    evidence = []
    for source, digest in dict.fromkeys((r.refs[0].rsplit(":", 1)[0], r.digest) for r in selected):
        entry = cases.cmd_add_evidence(command("add-evidence", "--file", str(folder / source),
                                               "--source-owner", first.company, "--period", first.end,
                                               "--independence", "unverified",
                                               "--description", "Selected statement rows, including comparative periods"))
        if entry["sha256"] != digest:
            raise FinDataError("Statement changed during registration. Inspect the case before continuing.")
        evidence.extend(["--reviewed-evidence", entry["evidence_id"]])
    cases.cmd_upsert_task(command("upsert-task", "--id", "T-1", "--title", "Compare selected statement rows",
                                  "--status", "done", "--request-ref", "INP-001", *evidence,
                                  "--outcome", "Compared original period columns and units at "
                                  + ", ".join(dict.fromkeys(ref for r in selected for ref in r.refs))))
    atomic_write_bytes(case / "working" / "answer.txt", (answer + "\n").encode())
    result = review_case_deliverables(case_dir=case, finish=True, summary_file="working/answer.txt")
    if not result["passed"]:
        return {"passed": False, "case_dir": str(case), "errors": result["errors"]}
    return {"passed": True, "case_dir": str(case), "checked": result["checked"],
            "owner_file": result["owner_file"], "answer": answer, "warnings": result["warnings"]}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        choices, omitted = preview(args.input)
        if args.pick:
            result = save(args, choices)
        else:
            start = max(0, args.offset)
            page = list(choices.items())[start:start + 60]
            result = {"preview": {k: f"{r.company} {r.scope} | {r.line()}" for k, r in page},
                      "next_offset": start + 60 if len(choices) > start + 60 else None,
                      "next": "Select a lead and counterpoint. Repeat with --pick ID ID --request QUESTION --action "
                              "RECOMMENDATION. Use qualitative wording. This creates and reviews the case."
                              if choices else "No supported pairs. Use the normal case workflow."}
        result["not_fully_compared"] = omitted
        print(json.dumps(result, ensure_ascii=True))
        return 0 if result.get("passed", True) else 1
    except (OSError, ValueError, FinDataError, cases.CaseError) as exc:
        print(json.dumps({"passed": False, "error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
