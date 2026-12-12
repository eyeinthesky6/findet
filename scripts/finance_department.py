#!/usr/bin/env python3
"""Discover and run installed finance workstreams for one company case."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from case_manager import CaseError, append_journal_entry, read_json
from discover import inspect_sources
from finance_close import ON_DEMAND, WORKSTREAMS, CaseInputMissing, FinanceClose, authorized_case_file
from finmath import FinDataError, atomic_write_text, sha256_file, workspace_output_path


@dataclass(frozen=True)
class Role:
    title: str
    purpose: str
    workstreams: tuple[str, ...]
    playbooks: tuple[str, ...]
    tools: tuple[str, ...] = ()


ROLES = {
    "cfo": Role("Chief financial officer", "Prioritize performance, liquidity and decisions for management.",
                ("cash", "controller", "budget", "profitability", "working_capital", "forecast"),
                ("monthly-founder-review.md", "cfo-cashflow-runway.md"),
                ("cfo_brief.py", "case_manager.py inbox", "case_manager.py set-goal", "finance_decisions.py list", "finance_decisions.py record")),
    "controller": Role("Financial controller", "Close the books and trace balances to independent evidence.",
                       ("bank_to_books", "cash", "controller", "inventory", "asset_continuity"),
                       ("controller-audit.md", "money-map.md"), ("review_report.py",)),
    "treasury": Role("Treasury", "Reconcile the bank, review liquidity and investigate cash at risk.",
                     ("bank_to_books", "cash", "working_capital", "forecast", "expense_channels"),
                     ("cfo-cashflow-runway.md", "general-leakage-triage.md"),
                     ("verify_checks.py bank-activity", "verify_checks.py bank-patterns", "verify_checks.py cross-border-transfers",
                      "verify_checks.py bank-review", "verify_checks.py spend-summary")),
    "payables": Role("Accounts payable and spend", "Verify obligations, approvals, vendors and payments.",
                     ("supplier_payments", "supplier_controls", "duplicate_payments", "vendor_controls", "procurement", "expense_channels"),
                     ("vendor-payments.md", "expense-heads-and-cost-projects.md"),
                     ("verify_checks.py completeness", "verify_checks.py discrepancies", "verify_checks.py invoice-forensics",
                      "case_manager.py reassess-payout", "case_manager.py reassess-supplier-credit")),
    "receivables": Role("Billing, credit and collections", "Trace sales to invoices, allocations and bank receipts.",
                        ("collections", "customer_controls", "working_capital"), ("revenue-receivables.md",), ("verify_checks.py register",)),
    "payroll": Role("Payroll review", "Check approved payroll and final settlements against bank outflows.",
                    ("payroll",), ("controller-audit.md",)),
    "tax": Role("Tax and compliance", "Reconcile scoped statutory records and prepare the review queue.",
                ("purchase_gst", "sales_gst", "tds"), ("gst-itc-reconciliation.md",),
                ("verify_checks.py jurisdiction-plan", "verify_checks.py in-discover", "verify_checks.py statutory-audit",
                 "verify_checks.py uk-discover", "verify_checks.py uk-audit", "verify_checks.py uae-discover", "verify_checks.py uae-audit",
                 "verify_checks.py us-discover", "verify_checks.py us-audit")),
    "planning": Role("Financial planning and analysis", "Compare budgets, business-line returns and forecast assumptions.",
                     ("cash", "budget", "profitability", "working_capital", "forecast"), ("cfo-cashflow-runway.md", "monthly-founder-review.md"),
                     ("finance_plan.py",)),
    "controls": Role("Internal controls and investigation", "Find process gaps, test plausible explanations and track remediation.",
                     ("supplier_controls", "procurement", "forensics", "operational_controls", "asset_continuity"),
                     ("process-discovery.md", "hypothesis-driven-investigation.md", "operational-fraud.md"),
                     ("verify_checks.py custom-rules", "verify_checks.py check-delta", "propose_hypotheses.py", "money_map.py",
                      "document_evidence.py", "finance_decisions.py propose")),
    "finance-systems": Role("Finance systems and reporting", "Find how finance information flows and check reports against original records.",
                            ("dashboard_review",), ("connected-evidence-and-public-research.md", "process-discovery.md"),
                            ("discover.py inspect", "map_table.py inspect", "map_table.py map", "profile_manager.py show",
                             "case_manager.py control-context", "finance_decisions.py propose", "finance_tracker.py prepare", "finance_tracker.py append")),
}


def catalog(roles: list[str]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in roles or list(ROLES):
        role = ROLES[key]
        detail: dict[str, Any] = {"title": role.title, "purpose": role.purpose, "workstreams": role.workstreams}
        if roles:
            detail["playbooks"] = ["playbooks/" + name for name in role.playbooks]
            detail["native_tools"] = role.tools
            detail["inputs"] = {name: {"required": WORKSTREAMS[name].required, "optional": WORKSTREAMS[name].optional,
                                      "options": WORKSTREAMS[name].options, "one_input_required": WORKSTREAMS[name].min_one_input}
                                for name in role.workstreams}
        result[key] = detail
    return {"roles": result, "coordinated_close_jurisdiction": "IN"}


def _inspect(case_path: Path, inputs: list[Path]) -> dict[str, Any]:
    case = workspace_output_path(case_path)
    manifest = read_json(case / "evidence-manifest.json")
    roots = [Path(root).resolve() for root in manifest.get("authorized_roots", [])] + [workspace_output_path("working", case)]
    packets: list[dict[str, Any]] = []
    blocked: list[dict[str, str]] = []
    for raw in inputs:
        try:
            path = authorized_case_file(case, roots, raw)
            if any(item["resolved_path"] == str(path) for item in packets):
                continue
            packets.extend(inspect_sources(inputs=[path], sample_rows=2)["files"])
        except (CaseError, FinDataError, OSError, ValueError) as exc:
            blocked.append({"file": raw.name, "reason": str(exc)})
    return {"files": packets, "blocked": blocked, "next": "Confirm business meaning and map only the records needed for this objective."}


def _gaps(workstreams: dict[str, Any]) -> list[dict[str, Any]]:
    gaps = []
    for name, result in workstreams.items():
        per_scope = result.get("accounts", [result])
        for index, item in enumerate(per_scope, 1):
            if item["status"] not in {"checked", "inputs_present", "not_applicable"} or item.get("findings"):
                details = {key: item[key] for key in ("status", "missing", "any_of", "coverage", "workstream", "reason", "findings") if key in item}
                if "accounts" in result:
                    details["plan_entry"] = index
                gaps.append({"workstream": name, **details})
    return gaps


def department(close: FinanceClose, roles: list[str], selected: list[str], *, preview: bool) -> dict[str, Any]:
    role_workstreams = {name for key in roles for name in ROLES[key].workstreams}
    role_ids = list(dict.fromkeys(roles)) if roles else [key for key, role in ROLES.items() if not selected or any(
        name in role.workstreams for name in selected
    )]
    chosen = selected or list(role_workstreams)
    if roles and set(selected) - role_workstreams:
        raise FinDataError("Select a workstream belonging to one of the requested roles.")
    with_brief = "cfo" in roles or (not selected and not roles) or (
        "draft_outlook" in close.plan and "budget" in close.workstreams(chosen)
    )
    if preview:
        workstreams: dict[str, Any] = {}
        for name in close.workstreams(chosen):
            workstreams[name] = close.assess_workstream(name, preview=True,
                                                       planned_cash=workstreams.get("cash", {}).get("status") == "inputs_present")
        result: dict[str, Any] = {"status": "preview", "scope": close.scope, "company_id": close.company}
        if with_brief:
            try:
                files, pending = close.brief_files()
                brief_ready = files or any(workstreams.get(key, {}).get("status") == "inputs_present" for key in ("cash", "forecast"))
                result["cfo_brief"] = {"status": "inputs_present"} if brief_ready else {
                    "status": "waiting_for_evidence", "any_of": ["pnl", "ar_ap", "cash", "forecast"],
                }
                if pending:
                    result["cfo_brief"] = {"status": "needs_review" if brief_ready else "waiting_for_evidence", "reason": pending[0]}
            except CaseInputMissing as exc:
                result["cfo_brief"] = {"status": "waiting_for_evidence", "reason": str(exc)}
            except (CaseError, FinDataError, OSError, ValueError) as exc:
                result["cfo_brief"] = {"status": "error", "reason": str(exc)}
    else:
        pack = close.run(chosen, include_brief=with_brief)
        workstreams = pack["modules"]
        ready = (chosen and not _gaps(workstreams) and not pack["task_errors"] and not pack["open_findings"]
                 and pack.get("report", {}).get("status") == "reviewed" and not pack["report"]["review"].get("warnings")
                 and pack.get("draft_outlook", {"status": "draft"})["status"] == "draft"
                 and pack["cfo_brief"]["status"] in {"checked", "not_requested"})
        result = {"status": "ready_for_role_review" if ready else pack["status"], "close_status": pack["status"],
                  "scope": pack["scope"], "company_id": pack["company_id"],
                  "management_pack": pack["management_pack"], "close_receipt": pack["file"],
                  "pending_workstreams": pack["pending_workstreams"],
                  "report": pack.get("report"), "task_errors": pack["task_errors"],
                  "cfo_brief": pack["cfo_brief"], "decision_followthrough": pack["decision_followthrough"]}
        if "draft_outlook" in pack:
            result["draft_outlook"] = pack["draft_outlook"]
    result["roles"] = {key: {"title": ROLES[key].title,
                             "workstreams": [name for name in ROLES[key].workstreams if name in workstreams],
                             "available_on_demand": [name for name in ROLES[key].workstreams if name in ON_DEMAND and name not in workstreams]}
                       for key in role_ids}
    result["workstreams"] = workstreams
    result["attention"] = _gaps(workstreams)
    brief = result.get("cfo_brief", {})
    if brief.get("status") in {"waiting_for_evidence", "needs_review", "error"}:
        entry = {"workstream": "cfo_brief", **{key: brief[key] for key in ("status", "missing", "any_of", "reason", "next_input", "actions") if key in brief}}
        if brief.get("actions"):
            result["attention"].insert(0, entry)
        else:
            result["attention"].append(entry)
    if not preview:
        receipt = close.directory / "department.json"
        result["receipt"] = str(receipt)
        atomic_write_text(receipt, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        append_journal_entry(close.case, {"action": "analysis", "tool": "finance_department.py",
                                         "workstreams": list(workstreams),
                                         "status": result["status"],
                                         "summary": f"Ran {len(workstreams)} finance workstreams. "
                                                    f"{len(result['attention'])} need attention.",
                                         "outputs": {"out_file": str(receipt), "out_sha256": sha256_file(receipt),
                                                     "management_pack": result.get("management_pack"),
                                                     "close_receipt": result.get("close_receipt")}})
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("catalog", help="List the roles or load one role's workstreams and tools.")
    inspect = sub.add_parser("inspect", help="Preview authorized inputs without guessing their business meaning.")
    inspect.add_argument("--case-dir", type=Path, required=True)
    inspect.add_argument("--input", type=Path, required=True, action="append")
    for command in (sub.add_parser("plan", help="Report which workstreams have inputs without executing checks."),
                    sub.add_parser("run", help="Run the whole monthly close or a selected role or module.")):
        command.add_argument("--case-dir", type=Path, required=True)
        command.add_argument("--plan", type=Path, help="Confirmed case evidence plan. Omit to surface workstream evidence gaps.")
        command.add_argument("--role", action="append", choices=tuple(ROLES), default=[])
        command.add_argument("--module", action="append", choices=tuple(WORKSTREAMS), default=[])
        command.add_argument("--run-key", help=argparse.SUPPRESS)
    listing.add_argument("--role", action="append", choices=tuple(ROLES), default=[])
    args = parser.parse_args(argv)
    try:
        if args.command == "catalog":
            result = catalog(list(dict.fromkeys(args.role)))
        elif args.command == "inspect":
            result = _inspect(args.case_dir, args.input)
        else:
            close = FinanceClose(args.case_dir, args.plan, run_key=args.run_key)
            if args.run_key and args.command == "run" and (close.directory / "department.json").exists():
                raise FinDataError("This workflow revision has a saved receipt. Resume it through finance operations.")
            result = department(close, args.role, args.module, preview=args.command == "plan")
        print(json.dumps(result, ensure_ascii=True))
    except (CaseError, FinDataError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
