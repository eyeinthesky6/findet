#!/usr/bin/env python3
"""Discover and run installed finance workstreams for one company case."""

from __future__ import annotations

import argparse
import csv
import json
import re
import shlex
import sqlite3
import sys
from uuid import uuid4
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from case_manager import CaseError, _read_jsonl, append_journal_entry, read_json, resolve_case_store_settings
import finance_review
from discover import inspect_sources
from investigation_history import investigations
from finance_decisions import FinanceDecisions, evidence_status
from jurisdictions import SUPPORTED_JURISDICTIONS
from finance_close import (
    EXPLICIT_MODULES, ON_DEMAND, RUN_WHEN_SUPPLIED, TAX_COUNTRIES, WORKSTREAMS, CaseInputMissing, FinanceClose, _next_check,
    authorized_case_file, open_repairs,
)
from finmath import ENGINE_TAG, FinDataError, atomic_write_text, sha256_file, workspace_output_path


@dataclass(frozen=True)
class Role:
    title: str
    purpose: str
    workstreams: tuple[str, ...]
    playbooks: tuple[str, ...]
    tools: tuple[str, ...] = ()
    review_limit: str = ""


ROLES = {
    "cfo": Role("Chief financial officer", "Prioritize performance, liquidity and decisions for management.",
                ("cash", "controller", "budget", "profitability", "working_capital", "forecast"),
                ("financial-inquiry.md", "monthly-founder-review.md", "cfo-cashflow-runway.md"),
                ("cfo_brief.py", "case_manager.py inbox", "case_manager.py set-goal", "finance_decisions.py list", "finance_decisions.py record")),
    "controller": Role("Financial controller", "Close the books and trace balances to independent evidence.",
                       ("bank_to_books", "cash", "controller", "inventory", "asset_continuity"),
                       ("controller-audit.md", "money-map.md"), ("review_report.py",)),
    "treasury": Role("Treasury", "Reconcile the bank, review liquidity and investigate cash at risk.",
                     ("bank_to_books", "cash", "working_capital", "forecast", "expense_channels", "bank_patterns"),
                     ("cfo-cashflow-runway.md", "financial-inquiry.md", "general-leakage-triage.md"),
                     ("verify_checks.py bank-activity", "verify_checks.py bank-patterns", "verify_checks.py cross-border-transfers",
                      "verify_checks.py bank-review", "verify_checks.py spend-summary")),
    "payables": Role("Accounts payable and spend", "Verify obligations, approvals, vendors and payments.",
                     ("supplier_payments", "supplier_controls", "duplicate_payments", "vendor_controls", "procurement", "expense_channels",
                      "discrepancies", "completeness"),
                     ("vendor-payments.md", "expense-heads-and-cost-projects.md"),
                     ("verify_checks.py completeness", "verify_checks.py discrepancies", "verify_checks.py invoice-forensics",
                      "case_manager.py reassess-payout", "case_manager.py reassess-supplier-credit")),
    "receivables": Role("Billing, credit and collections", "Trace sales to invoices, allocations and bank receipts.",
                        ("collections", "customer_controls", "working_capital", "register"), ("revenue-receivables.md",), ("verify_checks.py register",)),
    "payroll": Role("Payroll review", "Check approved payroll and final settlements against bank outflows.",
                    ("payroll",), ("controller-audit.md",)),
    "tax": Role("Tax investigation", "Reconcile statutory records and prepare an exception list for the adviser.",
                tuple(TAX_COUNTRIES), ("gst-itc-reconciliation.md",),
                ("verify_checks.py jurisdiction-plan", "verify_checks.py in-discover", "verify_checks.py statutory-audit",
                 "verify_checks.py uk-discover", "verify_checks.py uk-audit", "verify_checks.py uae-discover", "verify_checks.py uae-audit",
                 "verify_checks.py us-discover", "verify_checks.py us-audit"),
                "Investigation only. No certification, filing or portal changes. A qualified practitioner must review treatment."),
    "ca-cs": Role("CA/CS coordination and corporate governance",
                  "Prepare accounting and governance questions for the appropriate practitioner and track replies.",
                  ("controller", "bank_to_books", *TAX_COUNTRIES),
                  ("finance-department.md", "controller-audit.md", "gst-itc-reconciliation.md", "tasks-and-workflows.md"),
                  ("finance_tasks.py brief", "finance_tasks.py agenda", "finance_memory.py recall", "finance_resources.py find"),
                  "These checks cover financial records only. Verify corporate authority, professional advice and filing evidence separately. No certification or sign-off."),
    "commercial": Role("Commercial finance and contract performance",
                       "Trace agreed terms through delivery, billing, credits and settlement before a renewal or recovery.",
                       ("supplier_payments", "collections", "working_capital", "profitability", "procurement", "delivery_billing", "marketplace",
                        "discrepancies"),
                       ("finance-department.md", "vendor-payments.md", "revenue-receivables.md", "from-finding-to-action.md"),
                       ("case_manager.py reassess-supplier-credit", "finance_tasks.py brief", "finance_decisions.py propose",
                        "finance_decisions.py record", "state_store.py value-summary"),
                       "Confirm the effective agreement and amendments separately. A claim, credit note or promise alone cannot prove settlement."),
    "analytics": Role("Business and financial analytics",
                      "Explain changes in contribution and cash using operating records and test a practical intervention.",
                      ("profitability", "working_capital", "budget", "dashboard_review"),
                      ("finance-department.md", "monthly-founder-review.md", "financial-inquiry.md", "analysis-options.md"),
                      ("finance_tasks.py brief", "finance_decisions.py propose", "finance_memory.py recall", "map_table.py inspect"),
                      "A measured change alone cannot establish a cause or the savings achievable by exiting a business line."),
    "planning": Role("Financial planning and analysis", "Compare budgets, business-line returns and forecast assumptions.",
                     ("cash", "budget", "profitability", "working_capital", "forecast"), ("cfo-cashflow-runway.md", "monthly-founder-review.md"),
                     ("finance_plan.py", "scenario_plan.py")),
    "strategy": Role("Corporate strategy", "Compare growth, capital allocation and exit choices with the owner's priorities.",
                     ("profitability", "working_capital", "forecast", "asset_continuity"),
                     ("financial-inquiry.md", "monthly-founder-review.md", "cfo-cashflow-runway.md"),
                     ("finance_plan.py", "scenario_plan.py", "finance_memory.py recall", "finance_memory.py note", "cfo_brief.py")),
    "controls": Role("Internal controls and investigation", "Investigate suspicious transactions, fraud risks, leakage and control gaps. Test ordinary explanations and track remediation.",
                     ("supplier_controls", "procurement", "forensics", "bank_patterns", "operational_controls", "asset_continuity",
                      "register", "discrepancies", "completeness"),
                     ("process-discovery.md", "hypothesis-driven-investigation.md", "operational-fraud.md",
                      "connected-evidence-and-public-research.md"),
                     ("verify_checks.py forensics", "verify_checks.py custom-rules", "verify_checks.py check-delta", "propose_hypotheses.py", "money_map.py",
                      "verify_checks.py operational-review", "finance_review.py draft-sop", "finance_decisions.py propose")),
    "finance-systems": Role("Finance systems and reporting", "Find how finance information flows and check reports against original records.",
                            ("dashboard_review",), ("company-resources.md", "connected-evidence-and-public-research.md", "process-discovery.md"),
                            ("discover.py inspect", "discover.py compare", "map_table.py inspect", "map_table.py map", "profile_manager.py show",
                             "case_manager.py control-context", "finance_decisions.py propose", "finance_tracker.py prepare", "finance_tracker.py append",
                             "finance_resources.py find", "finance_resources.py save", "finance_resources.py dashboard")),
}


WORKPAPERS = {
    "treasury": "ladder", "payables": "approvals", "receivables": "compare", "payroll": "timeline",
    "controller": "compare", "tax": "compare", "ca-cs": "timeline", "commercial": "pilot", "analytics": "bridge",
    "planning": "ladder", "strategy": "pilot", "controls": "approvals", "finance-systems": "compare", "cfo": "ladder",
}
SPECIALIST_FIELDS = ("workpaper", "hold_if", "peer_check")
ACTION_FIELDS = (*SPECIALIST_FIELDS, "owner_choice", "team_work", "prepare", "verify_outcome", "decision_test", "handoff")


@dataclass(frozen=True)
class Objective:
    question: str
    checks: tuple[str, ...]
    verify: str
    challenge: str


def _examples() -> dict[str, Objective]:
    rows = read_json(Path(__file__).resolve().parents[1] / "references" / "owner-questions.json")
    result = {}
    for key, row in rows.items():
        checks = tuple(row["checks"])
        if not checks or set(checks) - WORKSTREAMS.keys():
            raise FinDataError(f"Check the example workstreams for {key}.")
        result[key] = Objective(row["question"], checks, row["verify"], row["challenge"])
    return result


try:
    OBJECTIVES = _examples()
except (AttributeError, OSError, KeyError, TypeError, ValueError):
    # Preset questions are optional. Reject requests for them until the file is restored.
    OBJECTIVES = {}


def question_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--question", help="Any owner question. Compose with selected checks or mapped inputs.")
    command.add_argument("--challenge", help="What could disprove this interpretation?")
    command.add_argument("--verify", help="Which later observation would establish the outcome?")


def inquiry_fields(data: dict[str, Any]) -> dict[str, str] | None:
    fields = {k: data.get(k) for k in ("question", "challenge", "verify")}
    if all(value is None for value in fields.values()):
        return None
    if any(not isinstance(v, str) or not v.strip() or len(v) > 600 or not v.isprintable() for v in fields.values()):
        raise FinDataError("Supply a short question, competing explanation and outcome test together.")
    return {key: str(value).strip() for key, value in fields.items()}


def selected_checks(objectives: list[str], modules: list[str]) -> list[str]:
    return list(dict.fromkeys([name for key in objectives for name in OBJECTIVES[key].checks] + modules))


def objective_review(questions: dict[str, Objective], result: dict[str, Any]) -> dict[str, Any]:
    answers = {}
    for key, obj in questions.items():
        gaps = [item for name in obj.checks for item in result["attention"] if item["workstream"] == name]
        ready = [name for name in obj.checks if result["workstreams"][name]["status"] in {"inputs_present", "checked"}]
        lead: dict[str, Any] = next((item for item in gaps if item.get("findings")), gaps[0] if gaps else {})
        inputs = lead.get("missing") or lead.get("any_of") or []
        review = {"question": obj.question, "verify": obj.verify, "challenge": obj.challenge,
                  "checks": list(obj.checks), "available_checks": ready,
                  "unresolved": len(gaps), "next_check": _next_check(lead) or obj.verify}
        if lead:
            name = lead["workstream"]
            review["workstream"] = name
            if result["status"] != "preview" and name not in result.get("task_errors", {}):
                review["task_id"] = "finance-close-" + name
            if inputs:
                field = inputs[0].replace("_", " ")
                review["next_input"] = field
                scope = result["scope"]
                review["internal_draft"] = (f"Subject · {field.capitalize()} for {scope['period']}\n\n"
                                            f"Please share or confirm the {field} for {scope['entity_id']} "
                                            f"for {scope['period']} so we can check this question.\n{obj.question}")
        answers[key] = review
    return answers


def _role_questions(*, strict: bool = True) -> dict[str, dict[str, str]]:
    """The agent chooses the perspective. These prompts do not classify records or authorize actions."""
    try:
        guidance = read_json(Path(__file__).resolve().parents[1] / "references" / "role-questions.json")
    except (OSError, ValueError):
        if strict:
            raise
        return {}
    if not isinstance(guidance, dict):
        if not strict:
            return {}
        raise FinDataError("Check the installed role-questions.json.")
    fields = ("goal", "tradeoff", "question", "investigate", "pattern_test", "challenge", "follow_up", *ACTION_FIELDS)
    for key in ROLES:
        row = guidance.get(key)
        if not isinstance(row, dict) or any(not isinstance(row.get(k), str) or not row[k].strip() for k in fields):
            if not strict:
                guidance.pop(key, None)
                continue
            raise FinDataError(f"Incomplete finance guidance for {key}. Check the installed role-questions.json.")
    return guidance


def _ideas() -> dict[str, dict[str, str]]:
    """Optional examples. One missing or malformed card must not prevent other work."""
    try:
        cards = read_json(Path(__file__).resolve().parents[1] / "references" / "role-improvements.json")
    except (CaseError, OSError, ValueError):
        return {}
    if not isinstance(cards, dict):
        return {}
    fields = ("baseline", "trial", "metric", "stop_if", "partner")
    return {key: row for key, row in cards.items() if key in ROLES and isinstance(row, dict)
            and all(isinstance(row.get(f), str) and row[f].strip() for f in fields)
            and row["partner"] in ROLES and row["partner"] != key}


def catalog(roles: list[str], *, brief: bool = False) -> dict[str, Any]:
    guidance = _role_questions()
    ideas = _ideas() if roles and not brief else {}
    result: dict[str, Any] = {}
    for key in roles or list(ROLES):
        role = ROLES[key]
        if brief:
            result[key] = {field: guidance[key][field] for field in ("goal", "tradeoff") if roles or field == "goal"}
            continue
        detail: dict[str, Any] = {"title": role.title, "purpose": role.purpose, "workstreams": role.workstreams,
                                  "goal": guidance[key]["goal"], "tradeoff": guidance[key]["tradeoff"],
                                  "owner_question": guidance[key]["question"], "challenge": guidance[key]["challenge"]}
        if role.review_limit:
            detail["review_limit"] = role.review_limit
        if roles:
            detail["review_guidance"] = {field: guidance[key][field] for field in (
                "investigate", "pattern_test", "challenge", "follow_up", *ACTION_FIELDS)}
            detail["playbooks"] = ["playbooks/" + name for name in role.playbooks]
            detail["team_review"] = "references/team-review.md"
            if key in {"controller", "planning", "finance-systems"}:
                detail["owner_books"] = "references/company-books.md"
            detail["native_tools"] = (*role.tools, "department_analysis.py " + WORKPAPERS[key])
            if key in {"planning", "treasury"}:
                detail["native_tools"] += ("department_analysis.py loan",)
            if key in {"planning", "analytics", "cfo"}:
                detail["native_tools"] += ("department_analysis.py variance",)
            detail["example_hypothesis"] = ideas.get(key)
            detail["inputs"] = {name: {"required": WORKSTREAMS[name].required, "optional": WORKSTREAMS[name].optional,
                                      **({"one_of": WORKSTREAMS[name].one_of} if WORKSTREAMS[name].one_of else {}),
                                      "options": WORKSTREAMS[name].options, "one_input_required": WORKSTREAMS[name].min_one_input}
                                for name in role.workstreams}
        result[key] = detail
    return {"roles": result, "coordinated_close_jurisdictions": list(SUPPORTED_JURISDICTIONS),
            "tax_workstreams": TAX_COUNTRIES}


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


def _unregistered(case: Path, manifest: dict[str, Any], folder: Path, brief: bool) -> dict[str, Any]:
    """Compare names only. A candidate has no established business meaning or evidence status."""
    from answer_figures import folders_in
    from discover import _SUPPORTED_SUFFIXES
    from finmath import configured_workspace

    root = folder.expanduser().absolute()
    workspace = configured_workspace()
    if (root.resolve() != root or not root.is_dir() or case.is_relative_to(root) or root.is_relative_to(case)
            or (workspace and (workspace / "findet-cases").is_relative_to(root))
            or (workspace and root.is_relative_to(workspace / "findet-cases"))
            or not any(root.is_relative_to(Path(p)) for p in manifest.get("authorized_roots", []))):
        raise FinDataError("Choose an authorized records folder for this case, outside private case files.")
    registered = {Path(row["resolved_path"]) for row in manifest["evidence"]}
    candidates: list[str] = []
    blocked: list[str] = []
    for directory in folders_in(root):
        try:
            if directory.resolve() != directory or not directory.is_relative_to(root):
                raise FinDataError("Check the records folder for a redirected subfolder.")
            for path in sorted(directory.iterdir()):
                if path.name.startswith((".", "~$")) or path.suffix.lower() not in _SUPPORTED_SUFFIXES:
                    continue
                if path in registered or path.is_dir():
                    continue
                name = path.relative_to(root).as_posix()
                if path.is_symlink() or path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
                    blocked.append(name)
                else:
                    candidates.append(name)
        except OSError:
            blocked.append(directory.relative_to(root).as_posix())
    return {"candidates": candidates[:5] if brief else candidates, "count": len(candidates),
            "blocked": blocked[:5] if brief else blocked, "blocked_count": len(blocked),
            "next": "Confirm entity, period, duplicates and relevant changes before registering or using a source."}


def _gaps(workstreams: dict[str, Any]) -> list[dict[str, Any]]:
    gaps = []
    for name, result in workstreams.items():
        per_scope = result.get("accounts", [result])
        for index, item in enumerate(per_scope, 1):
            if item["status"] not in {"checked", "inputs_present", "not_applicable"} or item.get("findings"):
                details = {key: item[key] for key in ("status", "missing", "any_of", "coverage", "workstream",
                                                       "reason", "findings", "answer", "next_check") if key in item}
                if "accounts" in result:
                    details["plan_entry"] = index
                gaps.append({"workstream": name, **details})
    return gaps


def _owner_review(names: list[str], result: dict[str, Any], previous: dict[str, Any],
                  guidance: dict[str, str], *, include_brief: bool) -> dict[str, Any]:
    """Surface independent leads for the host. A task transition is not a financial outcome."""
    leads: list[dict[str, Any]] = []
    brief = result["cfo_brief"]
    if include_brief and brief.get("status") not in {"checked", "not_requested"}:
        leads.append({"workstream": "cfo_brief", "status": brief["status"],
                      "actions": brief.get("actions", []), "check": brief.get("next_input") or _next_check(brief)})
    checked = []
    for name in names:
        stream = result["workstreams"][name]
        task = f"finance-close-{name}"
        before = previous.get(task, {})
        for index, item in enumerate(stream.get("accounts", [stream]), 1):
            if item["status"] == "not_applicable":
                continue
            lead = {"workstream": name, "status": item["status"], "task_id": task}
            if "accounts" in stream:
                lead["plan_entry"] = index
            if item.get("receipt"):
                lead["source"] = item["receipt"]["path"]
                if item["receipt"].get("sha256"):
                    lead["source_sha256"] = item["receipt"]["sha256"]
                report = result.get("report") or {}
                if item.get("answer") and (report.get("status") == "reviewed_in_part"
                                           or report.get("status") == "reviewed" and report["review"].get("passed") is True):
                    lead["checked_summary"] = item["answer"]
            if item.get("dependency"):
                lead["dependency"] = item["dependency"]
                lead.pop("task_id")
            if item.get("findings") or item["status"] != "checked":
                lead["check"] = _next_check(item)
                if before.get("status") == "done" and not item.get("dependency"):
                    lead["change"] = "Previously completed check needs review again."
                leads.append(lead)
            else:
                if before.get("status") == "blocked" and "accounts" not in stream:
                    lead["change"] = "Check now passed for the supplied scope. Verify the outcome separately."
                checked.append(lead)
    return {"goal": guidance["goal"], "tradeoff": guidance["tradeoff"],
            "question": guidance["question"], "investigate": guidance["investigate"], "challenge": guidance["challenge"],
            "pattern_test": guidance["pattern_test"], "actions": {field: guidance[field] for field in ACTION_FIELDS},
            "follow_up": guidance["follow_up"], "needs_attention": leads, "checked": checked,
            "report_status": (result.get("report") or {}).get("status", "unavailable")}


_PARTY = frozenset({"vendor_id", "supplier_id", "vendor_name", "supplier_name"})
_ACCOUNT = frozenset({"bank_account", "bank_account_no", "beneficiary_account", "account_number", "iban"})


def _record_kind(headings: set[str]) -> str:
    """Tell a mapped payment list, supplier list or bank change log by FinDet's own field names."""
    if not headings & _PARTY:
        return ""
    if headings & {"new_value", "new_bank_account"} and headings & {"old_value", "old_bank_account"}:
        return "vendor_changes"
    if {"payment_id", "date"} <= headings and headings & {"amount", "paid_amount"}:
        return "payments"
    return "vendors" if headings & _ACCOUNT and not headings & {"amount", "paid_amount", "invoice_id", "invoice_no"} else ""


def _mapped_records(close: FinanceClose) -> dict[str, list[Path]]:
    """Payment and supplier files that the plan already names, or that were mapped into the case's working folder."""
    found: dict[str, list[Path]] = {}
    for name, config in close.modules.items():
        for item in config if isinstance(config, list) else [config]:
            inputs = item.get("inputs") if isinstance(item, dict) else None
            for field, raw in (inputs if isinstance(inputs, dict) else {}).items():
                kind = "payments" if name == "duplicate_payments" and field == "input" else field
                if kind not in {"payments", "vendors", "vendor_changes"} or not isinstance(raw, str):
                    continue
                try:
                    path = authorized_case_file(close.case, close.roots, raw)
                except (FinDataError, OSError):
                    continue
                if path not in found.setdefault(kind, []):
                    found[kind].append(path)
    named = set(found)
    for path in sorted(close.working.glob("*.csv")):
        try:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                headings = {heading.strip().casefold() for heading in next(csv.reader(stream), [])}
        except (OSError, UnicodeDecodeError, csv.Error):
            continue
        if (kind := _record_kind(headings)) and kind not in named:
            found.setdefault(kind, []).append(path)
    return found


def _command(*args: str | Path) -> str:
    here = Path(__file__).resolve().parent
    script, *rest = args
    return shlex.join(["python", (here / script).as_posix(), *(arg.as_posix() if isinstance(arg, Path) else arg for arg in rest)])


def _ran_on_all_months(close: FinanceClose, spec: str, files: list[Path]) -> bool:
    """Whether the case already holds this unscoped check of the same files as they are now."""
    log = close.case / "investigation-log.jsonl"
    changed = max(path.stat().st_mtime for path in files)
    for line in log.read_text(encoding="utf-8").splitlines() if log.is_file() else []:
        entry = json.loads(line) if f"verify_checks.py {spec}" in line else {}
        if (entry.get("tool") == f"verify_checks.py {spec}" and "review_scope" not in (entry.get("parameters") or {})
                and {str(path) for path in files} <= set(entry.get("inputs") or [])
                and datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00")).timestamp() + 1 > changed):
            return True
    return False


def run_next(close: FinanceClose, plan: Path | None, names: set[str], ran: set[str]) -> list[dict[str, Any]]:
    """Checks outside this run whose records are already here, each with the command that runs it."""
    records = _mapped_records(close)
    steps: list[dict[str, Any]] = []
    for name in (name for name in ON_DEMAND if name in names - ran):
        if name in close.modules and plan is not None:
            if "not_applicable" not in close.modules[name]:
                command = _command("finance_department.py", "run", "--case-dir", close.case, "--plan", close._input(plan), "--module", name)
                steps.append({"check": name, "why": "The plan already has its records.", "command": command})
            continue
        needed, optional, fields = {
            "duplicate_payments": ("payments", (), {"payments": "input"}),
            "vendor_controls": ("vendors", ("payments", "vendor_changes"), {}),
            "forensics": ("payments", ("vendors",), {}),
        }.get(name, ("", (), {}))
        if not records.get(needed):
            continue
        if len(records[needed]) > 1:
            steps.append({"check": name, "why": f"The case holds more than one {needed} file. Choose one and add it to the plan.",
                          "choose_from": [path.name for path in records[needed]]})
            continue
        chosen = {kind: records[kind][0] for kind in (needed, *optional) if len(records.get(kind, [])) == 1}
        spec = WORKSTREAMS[name]
        if _ran_on_all_months(close, spec.command, list(chosen.values())):
            continue
        flags = [part for kind, path in chosen.items() for part in ("--" + fields.get(kind, kind).replace("_", "-"), path)]
        steps.append({"check": name, "why": f"The case already has {', '.join(path.name for path in chosen.values())}. This reads every month in the file.",
                      "command": _command("verify_checks.py", spec.command, "--case-dir", close.case, *flags, "--default-currency",
                                          close.scope["currency"], "--out", close.working / f"{name.replace('_', '-')}-all-months.json")})
    return steps


def _gave_result(result: dict[str, Any]) -> bool:
    """A check gave a result when at least one of its accounts or registrations was compared."""
    return any(item["status"] in {"checked", "needs_review"} for item in result.get("accounts", [result]))


def department(close: FinanceClose, roles: list[str], selected: list[str], *, preview: bool,
               objectives: list[str] | None = None, inquiry: dict[str, str] | None = None,
               review_days: dict[str, int] | None = None, plan: Path | None = None) -> dict[str, Any]:
    selected = selected_checks(objectives or [], selected)
    role_workstreams = {name for key in roles for name in ROLES[key].workstreams}
    role_ids = list(dict.fromkeys(roles)) if roles else [key for key, role in ROLES.items() if not selected or any(
        name in role.workstreams for name in selected
    )]
    chosen = selected or [name for name in role_workstreams if name in close.modules or (
        name not in EXPLICIT_MODULES and name not in RUN_WHEN_SUPPLIED
        and TAX_COUNTRIES.get(name, close.scope["jurisdiction"]) == close.scope["jurisdiction"])]
    if roles and not chosen:
        raise FinDataError("No matching workstream for these roles in this jurisdiction.")
    questions = {key: OBJECTIVES[key] for key in objectives or []}
    if inquiry:
        if not chosen:
            chosen = list(close.modules)
        if not chosen:
            raise FinDataError("Supply a question, challenge, verification test and selected checks or mapped records.")
        questions["custom"] = Objective(inquiry["question"], tuple(dict.fromkeys(chosen)),
                                        inquiry["verify"], inquiry["challenge"])
    if roles and set(selected) - role_workstreams:
        raise FinDataError("Select a workstream belonging to one of the requested roles.")
    # A supplied cash plan unlocks Strategy's forecast. A narrow module request stays narrow.
    # Recurring intake has already restricted the plan to its approved workstreams.
    if "strategy" in roles and not selected and "cash" in close.modules and "cash" not in chosen:
        chosen.append("cash")
    with_brief = "cfo" in roles or (not selected and not roles) or (
        "draft_outlook" in close.plan and "budget" in close.workstreams(chosen)
    )
    previous: dict[str, Any] = {}
    guidance: dict[str, dict[str, str]] = {}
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
        board = workspace_output_path("tasks.json", close.case)
        previous = {row["id"]: row for row in read_json(board)["tasks"]} if board.is_file() else {}
        guidance = _role_questions(strict=False)
        close.review_keys = {}
        pack = close.run(chosen, include_brief=with_brief)
        workstreams = pack["modules"]
        ready = (chosen and not _gaps(workstreams) and not pack["task_errors"] and not pack["open_findings"]
                 and pack.get("report", {}).get("status") == "reviewed" and pack["report"]["review"].get("passed") is True
                 and not pack["report"]["review"].get("warnings")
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
    role_details: dict[str, dict[str, Any]] = {
        key: {
            "title": ROLES[key].title,
            "workstreams": [name for name in workstreams if name in ROLES[key].workstreams
                            or (key == "strategy" and name == "cash" and "forecast" in workstreams)],
            "available_on_demand": [name for name in ROLES[key].workstreams if name in ON_DEMAND and name not in workstreams
                                    and TAX_COUNTRIES.get(name, close.scope["jurisdiction"]) == close.scope["jurisdiction"]],
        }
        for key in role_ids
    }
    result["roles"] = role_details
    result["workstreams"] = workstreams
    if steps := run_next(close, plan, {name for key in role_ids for name in ROLES[key].workstreams}, set(workstreams)):
        result["run_next"] = steps
    for key, role in role_details.items():
        if ROLES[key].review_limit:
            role["review_limit"] = ROLES[key].review_limit
    result["attention"] = _gaps(workstreams)
    brief = result.get("cfo_brief", {})
    if brief.get("status") in {"waiting_for_evidence", "needs_review", "error"}:
        entry = {"workstream": "cfo_brief", **{key: brief[key] for key in ("status", "missing", "any_of", "reason", "next_input", "actions") if key in brief}}
        if brief.get("actions"):
            result["attention"].insert(0, entry)
        else:
            result["attention"].append(entry)
    if questions:
        result["objectives"] = objective_review(questions, result)
    if not preview:
        pending_decisions = [row for row in result["decision_followthrough"]["items"] if row.get("compare_with")]
        result["needs_cfo_review"] = sorted({row["decision_id"] for row in pending_decisions})
        if pending_decisions:
            result["status"] = "open"
        verified = None
        if close.repair_ref:
            module = workstreams[selected[0]]
            if (module["status"] in {"checked", "needs_review"} and not result["task_errors"]
                    and (result.get("report") or {}).get("status") == "reviewed"
                    and result["report"]["review"].get("passed") is True
                    and all(c["status"] in {"checked", "needs_review"} and c.get("receipt")
                            and not any(g.get("kind") == "check_input_scope_unverified" for g in c.get("coverage", []))
                            for c in module.get("accounts", [module]))):
                verified = close.repair_ref
                result["verified_repair"] = verified
        defects = []
        for name, item in workstreams.items():
            failed = next((c for c in item.get("accounts", [item]) if c.get("tool_defect")), None)
            if failed and name not in close.holds:
                defects.append(_defect(name, "runtime", failed["reason"]))
        repairs = [issue for issue in close.holds.values() if issue["ref"] != verified] + defects
        result["repair_first"] = repairs
        if repairs:
            result["status"] = "open"
        for key, role in role_details.items():
            if key not in guidance:
                result["status"] = "open"
                result["task_errors"][key] = {"status": "error", "reason": "Repair the installed role guidance."}
                role["handover"] = {"from_role": key, "repair_first": [result["task_errors"][key]],
                                    "open": [], "authority": "No guidance available. Check individual receipts."}
                continue
            role["owner_review"] = _owner_review(role["workstreams"], result, previous, guidance[key],
                                                  include_brief=key == "cfo")
            role["handover"] = {
                "from_role": key, "handoff": guidance[key]["handoff"],
                "improvement_topic": "improvement/" + key,
                "repair_first": [repair for repair in repairs if key in repair["roles"]],
                "open": [{**lead, "shared_with": [k for k, other in ROLES.items()
                                                  if k != key and lead["workstream"] in other.workstreams]}
                         for lead in role["owner_review"]["needs_attention"]],
                "authority": "Review only. No new access or action permission.",
            }
        result["review_keys"] = close.review_keys
        if review_days is not None:
            result["review_days"] = review_days
        receipt = close.directory / "department.json"
        manifest = read_json(close.case / "evidence-manifest.json")
        ids = [e["evidence_id"] for e in manifest["evidence"]]
        leads = [finance_review.lead("department", gap, manifest, ids, task="finance-close-" + gap["workstream"])
                 for gap in result["attention"]]
        if review := finance_review.advice({"open": len(leads)}, conflicts=len(result["needs_cfo_review"])):
            result["cfo_review"] = review
        result["receipt"] = str(receipt)
        atomic_write_text(receipt, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        append_journal_entry(close.case, {"action": "analysis", "tool": "finance_department.py",
                                         "roles": {key: role["workstreams"] for key, role in role_details.items()},
                                         "review_events": leads, "defects": defects, "verified_repair": verified,
                                         "objectives": result.get("objectives", {}),
                                         "workstreams": list(workstreams),
                                         "roles_requested": roles,
                                         "roles_run": [key for key in role_ids if any(
                                             name in workstreams and _gave_result(workstreams[name]) for name in ROLES[key].workstreams)],
                                         "check_status": {name: item["status"] for name, item in workstreams.items()},
                                         "status": result["status"],
                                         "summary": f"Ran {len(workstreams)} finance workstreams. "
                                                    f"{len(result['attention'])} need attention.",
                                         "outputs": {"out_file": str(receipt), "out_sha256": sha256_file(receipt),
                                                     "management_pack": result.get("management_pack"),
                                                     "close_receipt": result.get("close_receipt")}})
        from department_report import publish
        result["team"] = publish(close.case)
    return result


def _receipt_index(result: dict[str, Any]) -> dict[str, Any]:
    """Return routing information only. The full department receipt stays in the case."""
    report = result.get("report") or {}
    review = report.get("review") or {}
    attention: dict[str, int] = {}
    for item in result["attention"]:
        key = item["workstream"]
        attention[key] = attention.get(key, 0) + 1
    return {
        **{key: result[key] for key in ("company_id", "scope", "status", "receipt", "management_pack")},
        "preview_only": True,
        **({"objectives": result["objectives"]} if "objectives" in result else {}),
        "roles": {key: role["workstreams"] for key, role in result["roles"].items()},
        "review_limits": {key: role["review_limit"] for key, role in result["roles"].items() if "review_limit" in role},
        "workstreams": {key: item.get("status", "see_receipt") for key, item in result["workstreams"].items()},
        "attention_by_workstream": attention,
        "repair_first": result.get("repair_first", []),
        **({"verified_repair": result["verified_repair"]} if result.get("verified_repair") else {}),


        **({"run_next": result["run_next"]} if "run_next" in result else {}),
        **({"withheld": report["withheld"]} if report.get("withheld") else {}),
        "options_to_compare": len(result["needs_cfo_review"]),
        **({"cfo_review": result["cfo_review"]} if "cfo_review" in result else {}),
        "task_error_count": len(result["task_errors"]),
        "report_status": report.get("status", "unavailable"),
        "review_passed": review.get("passed"),
        "warning_count": len(review["warnings"]) if isinstance(review.get("warnings"), list) else None,
        "next": ("Resolve the reported defects before using affected checks." if result.get("repair_first") else
                 "Read selected roles.<role>.owner_review and supporting records in the receipt before concluding."),
    }


def _defect(name: str, reporter: str, reason: str) -> dict[str, Any]:
    if not reason.strip() or len(reason) > 500:
        raise FinDataError("Give a short reproducible defect description without private records.")
    return {"workstream": name, "reported_by": reporter, "ref": uuid4().hex, "reason": reason.strip(),
            "roles": [key for key, role in ROLES.items() if name in role.workstreams],
            "action": "Repair the tool, rerun this module with --repair-ref and verify the result."}


def _saved_output(path: str, digest: str, root: Path) -> Path:
    target = Path(path).resolve()
    if not target.is_relative_to(root) or not target.is_file() or sha256_file(target) != digest:
        raise ValueError("Missing or changed review receipt.")
    return target


def review_intervals(values: list[str]) -> dict[str, int]:
    intervals = {}
    for raw in values:
        name, _, days = raw.partition("=")
        if name in intervals or not re.fullmatch("[0-9]{1,4}", days):
            raise FinDataError("Use one --review-every NAME=DAYS per interval.")
        intervals[name] = int(days)
    return intervals


def _check_history(case: Path, company: str, scope: dict[str, Any], *, days: int | None = None,
                   overrides: dict[str, int] | None = None,
                   keys: dict[str, list[str]] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Keep the latest attempt and last intact check separately for each role and stream."""
    now = datetime.now(timezone.utc)
    root = workspace_output_path("working/finance-close", case)
    latest: dict[str, dict[str, Any]] = {}
    history: dict[str, dict[str, Any]] = {role: {} for role in ROLES}
    for entry in reversed(_read_jsonl(workspace_output_path("investigation-log.jsonl", case))):
        if entry.get("tool") != "finance_department.py" or entry.get("action") != "analysis":
            continue
        names = set(entry.get("workstreams", [])) & WORKSTREAMS.keys()
        recorded = entry.get("roles", {})
        if recorded:
            names = {name for name in names if name not in latest or any(
                name in streams and not history[role].get(name, {}).get("last_checked_at")
                for role, streams in recorded.items() if role in history)}
        if not names:
            continue
        attempt = {"state": "unverified", "attempted_at": entry.get("timestamp")}
        try:
            outputs = entry["outputs"]
            path = _saved_output(outputs["out_file"], outputs["out_sha256"], root)
            doc = read_json(path)
            if (not isinstance(doc.get("workstreams"), dict) or not isinstance(doc.get("roles"), dict)
                    or not isinstance(doc.get("review_days", {}), dict) or not isinstance(doc.get("review_keys", {}), dict)
                    or not isinstance(doc.get("report") or {}, dict)
                    or not isinstance((doc.get("report") or {}).get("review") or {}, dict)
                    or any(not isinstance(row, dict) or not isinstance(row.get("workstreams"), list)
                           for row in doc["roles"].values())):
                raise ValueError("Incomplete department receipt.")
            when = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
            if when > now or doc["scope"] != scope or doc["company_id"] != company:
                raise ValueError("Check the original case scope and timestamp.")
        except (AttributeError, CaseError, KeyError, OSError, OverflowError, TypeError, ValueError):
            for name in names:
                latest.setdefault(name, attempt.copy())
                for role in ROLES:
                    if name in recorded.get(role, []):
                        history[role].setdefault(name, attempt.copy())
            continue
        report = doc.get("report") or {}
        review = report.get("review") or {}
        review_open = (report.get("status") != "reviewed" or review.get("passed") is not True
                       or review.get("warnings") or doc.get("task_errors"))
        for name in names:
            roles = [key for key, role in doc["roles"].items() if key in ROLES and name in role["workstreams"]]
            interval = (overrides or {}).get(name, days if days is not None else doc.get("review_days", {}).get(name, 30))
            current: dict[str, Any] = {**attempt, "receipt": str(path), "roles": roles, "review_days": interval}
            latest.setdefault(name, current)
            for role in roles:
                history[role].setdefault(name, current)
            item = doc["workstreams"].get(name)
            if not isinstance(item, dict) or not item.get("status") or type(interval) is not int or interval < 1:
                continue
            checks = item.get("accounts", [item])
            if (not isinstance(checks, list) or not checks or any(
                    not isinstance(c, dict) or not c.get("status") or type(c.get("findings", 0)) is not int for c in checks)):
                continue
            if any(c.get("tool_defect") for c in checks):
                current.update(state="repair_first", result="error")
                continue
            if any(c["status"] not in {"checked", "needs_review"} for c in checks):
                current["state"] = "not_applicable" if item["status"] == "not_applicable" else "incomplete"
                current["result"] = item["status"]
                continue
            try:
                due_at = when + timedelta(days=interval)
                for check in checks:
                    saved = check["receipt"]
                    _saved_output(saved["path"], saved["sha256"], path.parent)
            except (KeyError, OSError, OverflowError, TypeError, ValueError):
                continue
            if not doc.get("review_keys", {}).get(name) or entry.get("engine") != ENGINE_TAG:
                state = "unverified"
            elif keys is not None and doc["review_keys"][name] != keys.get(name):
                state = "changed"
            elif now >= due_at:
                state = "overdue"
            elif review_open or any(c["status"] == "needs_review" or c.get("findings") for c in checks):
                state = "follow_up"
            else:
                state = "recent"
            current.update(state=state, review_open=bool(review_open),
                           next_due_at=due_at.isoformat().replace("+00:00", "Z"),
                           findings=sum(c.get("findings", 0) for c in checks))
            current["last_checked_at"] = entry["timestamp"]
            for role in roles:
                last = history[role][name]
                if "last_checked_at" not in last:
                    history[role][name] = {**last, "last_checked_at": entry["timestamp"],
                                           "last_checked_receipt": str(path)}
    for name, issue in open_repairs(case).items():
        hold = {"state": "repair_first", "defect": issue}
        latest[name] = {**latest.get(name, {}), **hold}
        for owner in issue["roles"]:
            history[owner][name] = {**history[owner].get(name, {}), **hold}
    return latest, history


def _trial_status(memory: FinanceDecisions, topic: str, row: dict[str, Any] | None,
                  hashes: dict[Path, str]) -> dict[str, Any]:
    if row is None:
        return {"topic": topic, "state": "unreviewed"}
    event = row["event"]
    if not isinstance(event, dict):
        raise FinDataError("Unreadable improvement revision.")
    status = evidence_status(event, hashes=hashes)
    review = event.get("review_on")
    kind = event["kind"]
    state = {"proposal": "await_decision", "accepted": "check_owner_terms", "outcome": "outcome_recorded",
             "observation": "investigate", "lesson": "reviewed"}.get(kind, kind)
    if not isinstance(kind, str):
        raise FinDataError("Invalid improvement record.")
    if status in {"stale", "recheck_access"}:
        state = "recheck_source"
    elif review and review <= memory.month_end.isoformat():
        state = "review_due"
    elif kind in {"lesson", "outcome"} and not review and row["period"] < memory.scope["period"]:
        state = "reassess"
    return {"topic": topic, "state": state, "kind": kind, "revision": row["revision"],
            "period": row["period"], "source_status": status, "basis": event.get("basis"),
            "review_on": review, "next_check": event.get("next_check", "")[:240]}


_MEMORY_ERRORS = (CaseError, FinDataError, OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError)


def _improvements(case: Path, roles: dict[str, Any], *, brief: bool = False,
                  checks: dict[str, Any] | None = None) -> dict[str, Any]:
    """Company-scoped decision history is independent of successful check receipts."""
    try:
        memory = FinanceDecisions(case, read_only=True)
        latest = memory.store.latest_topics(memory.company, memory.scope, ["improvement/" + role for role in roles])
    except _MEMORY_ERRORS:
        return {"status": "memory_unavailable", "execution_authorized": False}
    groups: dict[str, list[str]] = {}
    details = {}
    hashes: dict[Path, str] = {}
    for key in roles:
        topic = "improvement/" + key
        try:
            item = _trial_status(memory, topic, latest.get(topic), hashes)
        except _MEMORY_ERRORS:
            item = {"state": "memory_unavailable", "topic": "improvement/" + key}
        if checks is not None:
            blocked = [name for name in ROLES[key].workstreams if checks.get(name, {}).get("defect")]
            if blocked:
                item.update(prior_state=item["state"], state="repair_first", blocked_by=blocked)
            elif item["state"] == "unreviewed" and roles[key] is not None:
                item["state"] = "explore" if roles[key].get("recent") or roles[key].get("follow_up") else "find_baseline"
        groups.setdefault(item["state"], []).append(key)
        details[key] = item
    follow_up = ("recheck_source", "review_due", "check_owner_terms", "investigate", "reassess", "explore")
    return {"as_of": memory.month_end.isoformat(), "by_state": groups, "execution_authorized": False,
            "review_queue": [key for state in follow_up for key in groups.get(state, [])],
            **({} if brief else {"roles": details})}


def department_history(case: Path, company: str, scope: dict[str, Any], *,
                       brief: bool, roles: list[str] | None = None) -> dict[str, Any]:
    """Dates come from verified case receipts. Only coverage with a plan can assess live inputs."""
    latest, history = _check_history(case, company, scope)
    summary: dict[str, Any] = {}
    unrun = []
    requested = roles or list(ROLES)
    for key in requested:
        checks = history[key]
        completed = [c["last_checked_at"] for c in checks.values() if c.get("last_checked_at")]
        if not completed:
            unrun.append(key)
        if not checks and brief:
            continue
        pending = {name: c["state"] for name, c in checks.items()
                   if c["state"] not in {"recent", "not_applicable"}}
        dates = [c["next_due_at"] for c in checks.values() if c.get("next_due_at")]
        summary[key] = {
            "last_checked_at": max(completed, default=None),
            "last_attempted_at": max((c["attempted_at"] for c in checks.values() if c.get("attempted_at")), default=None),
            "next_due_at": min(dates, default=None),
            **({"attention": pending} if pending else {}),
        }
        if not brief:
            summary[key]["checks"] = {name: checks.get(name, {"state": "never_run"}) for name in ROLES[key].workstreams}
    repairs = list({state["defect"]["ref"]: state["defect"] for key in summary
                    for state in history[key].values() if state.get("defect")}.values())
    return {"period": scope["period"], "roles": summary, "without_completed_checks": unrun,
            "improvements": _improvements(case, dict.fromkeys(requested), brief=brief, checks=latest),
            "repair_first": repairs,
            "next": ("Resolve reported defects first. Continue independent checks only." if repairs else
                     "Check coverage with the current plan for changed evidence and work still due.")}


def coverage(close: FinanceClose, days: int | None, overrides: dict[str, int] | None = None) -> dict[str, Any]:
    """Inspect every role, but execute only checks with a confirmed plan on request."""
    if days is not None and not 1 <= days <= (datetime.max.date() - datetime.now(timezone.utc).date()).days:
        raise FinDataError("Choose a positive review interval in days.")
    overrides = overrides or {}
    if days is not None and overrides:
        raise FinDataError("Choose either a common --days interval or individual --review-every checks.")
    for name, interval in overrides.items():
        if name not in close.modules or not 1 <= interval <= 3650:
            raise FinDataError("Choose a mapped check and 1 to 3650 days for --review-every CHECK=DAYS.")
    close.review_keys = {}
    items: dict[str, Any] = {}
    for name in WORKSTREAMS:
        planned_cash = items.get("cash", {}).get("status") == "inputs_present"
        items[name] = close.assess_workstream(name, preview=True, planned_cash=planned_cash)
    latest, history = _check_history(close.case, close.company, close.scope, days=days, overrides=overrides, keys=close.review_keys)
    due: set[str] = set()
    roles: dict[str, Any] = {}
    for name, item in items.items():
        item.update(latest.get(name, {"state": "never_run"}))
        if item.get("defect"):
            continue
        if item["status"] == "not_applicable":
            item["state"] = "not_applicable"
        elif name not in close.modules:
            item["state"] = "unmapped"
        elif item["status"] not in {"inputs_present", "depends_on"} and not item.get("partial_check"):
            item["state"] = item["status"]
        elif item["state"] not in {"recent", "follow_up"}:
            due.add(name)
    for key, role in ROLES.items():
        groups: dict[str, list[str]] = {}
        for name in role.workstreams:
            item = items[name]
            if item["state"] in {"recent", "follow_up"}:
                own = history[key].get(name, {})
                if own.get("state") not in {"recent", "follow_up"}:
                    due.add(name)
                    group = "due"
                else:
                    group = "follow_up" if "follow_up" in (own["state"], item["state"]) else "recent"
            elif name in due:
                group = "due"
            else:
                group = "not_applicable" if item["state"] == "not_applicable" else "gaps"
            groups.setdefault(group, []).append(name)
        roles[key] = groups
    if "cash" in close.modules and items["cash"]["status"] == "inputs_present" and (
            "controller" in due or ("forecast" in due and items["forecast"]["status"] == "depends_on")):
        due.add("cash")
    # Flag potential reuse for the agent. A mapping for one check never silently authorizes another.
    investigation = items["forensics"]
    if investigation["state"] == "unmapped":
        candidates = [f"{name}.{field}" for name, config in close.modules.items()
                      if items[name]["status"] == "inputs_present" and isinstance(config, dict)
                      for field in WORKSTREAMS["forensics"].optional if field in config.get("inputs", {})]
        investigation["confirm_inputs_from"] = candidates
        investigation["next_check"] = "Confirm mappings for forensics. For bank-only records use bank-patterns."
    if items["bank_patterns"]["state"] == "unmapped" and items["cash"]["status"] == "inputs_present":
        items["bank_patterns"].update(confirm_inputs_from=["cash.bank_statements"],
                                     next_check="Confirm scoped posted rows, sign convention and return coverage separately.")
    intervals = {name: items[name].get("review_days", days or 30) for name in close.modules}
    intervals.update(overrides)
    values = set(intervals.values())
    return {"company_id": close.company, "scope": close.scope, "roles": roles, "review_days": intervals,
            "days": next(iter(values), days or 30) if len(values) <= 1 else None,
            "interval_guidance": ("Use 30 days only as a fallback. Set --review-every CHECK=DAYS to fit the business cycle, "
                                  "data freshness, financial health, owner priorities and task criticality. "
                                  "Review urgent changes now. This does not schedule work."),
            "improvements": _improvements(close.case, roles, checks=items),
            "repair_first": sorted(name for name, item in latest.items() if item["state"] == "repair_first"),
            "run_modules": close.workstreams(list(due)) if due else [], "workstreams": items}


def _batch(scan: dict[str, Any], limit: int) -> list[str]:
    """Spend the batch on distinct due checks. Keep cash dependencies in the same close."""
    if limit < 1:
        raise FinDataError("Choose a positive batch size.")
    items = scan["workstreams"]
    due = scan["run_modules"]
    cash_needed = {"controller", "forecast"} & set(due) if "cash" in due else set()
    if items["forecast"]["status"] != "depends_on":
        cash_needed.discard("forecast")
    candidates = [name for name in due if name != "cash" or not cash_needed]

    def priority(name: str) -> tuple[bool, bool, str]:
        info = items[name]
        return (info["state"] == "incomplete", name not in {"forensics", "bank_patterns"},
                info.get("attempted_at") or "")

    chosen = set(sorted(candidates, key=priority)[:limit])
    if cash_needed & chosen:
        chosen.add("cash")
    return [name for name in due if name in chosen]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("catalog", help="List the roles or load one role's workstreams and tools.")
    inspect = sub.add_parser("inspect", help="Preview authorized inputs without guessing their business meaning.")
    inspect.add_argument("--case-dir", type=Path, required=True)
    inspect.add_argument("--input", type=Path, required=True, action="append")
    scan = sub.add_parser("coverage", help="Find checks due across roles for one scoped monthly case.")
    scan.add_argument("--case-dir", type=Path, required=True)
    scan.add_argument("--plan", type=Path, required=True)
    scan.add_argument("--days", type=int, help="Override all intervals for this review. Otherwise use saved intervals or 30 days.")
    scan.add_argument("--review-every", action="append", default=[], metavar="CHECK=DAYS",
                      help="Set a mapped check's interval by risk and data availability. Repeat for other checks.")
    scan.add_argument("--batch-size", type=int, help="Limit due checks in this pass, plus any required cash check.")
    scan.add_argument("--until-blocked", action="store_true", help="Run every runnable batch once and report gaps and unresolved checks.")
    scan.add_argument("--run-due", action="store_true", help="Run the listed mapped checks once and return a receipt index.")
    history = sub.add_parser("history", help="Show the latest attempts, completed checks and next review dates without a plan.")
    history.add_argument("--case-dir", type=Path, required=True)
    selection = history.add_mutually_exclusive_group()
    selection.add_argument("--role", action="append", choices=tuple(ROLES))
    selection.add_argument("--records", type=Path, help="List unregistered file candidates in an authorized records folder.")
    history.add_argument("--brief", action="store_true")
    run = sub.add_parser("run", help="Run the whole monthly close or a selected role or module.")
    flag = sub.add_parser("flag-defect", help="Hold a broken workstream for repair across the case.")
    flag.add_argument("--case-dir", type=Path, required=True)
    flag.add_argument("--role", required=True, choices=tuple(ROLES))
    flag.add_argument("--module", required=True, choices=tuple(WORKSTREAMS))
    flag.add_argument("--reason", required=True)
    run.add_argument("--repair-ref", help="Verify a repair with one targeted module rerun.")
    run.add_argument("--brief", action="store_true", help="Print a small index and save the complete receipt.")
    for command in (sub.add_parser("plan", help="Report which workstreams have inputs without executing checks."), run):
        command.add_argument("--case-dir", type=Path, required=True)
        command.add_argument("--plan", type=Path, help="Confirmed case evidence plan. Omit to surface workstream evidence gaps.")
        command.add_argument("--role", action="append", choices=tuple(ROLES), default=[])
        command.add_argument("--module", action="append", choices=tuple(WORKSTREAMS), default=[])
        command.add_argument("--objective", action="append", choices=tuple(OBJECTIVES), default=[])
        command.add_argument("--run-key", help=argparse.SUPPRESS)
        question_arguments(command)
    listing.add_argument("--role", action="append", choices=tuple(ROLES), default=[])
    listing.add_argument("--objectives", action="store_true", help="List owner questions and the checks they run.")
    listing.add_argument("--brief", action="store_true", help="Show goals only, plus trade-offs for selected roles.")
    args = parser.parse_args(argv)
    try:
        if args.command == "catalog":
            result = catalog(list(dict.fromkeys(args.role)), brief=args.brief)
            if args.objectives:
                if not OBJECTIVES:
                    raise FinDataError("Repair the installed owner-questions.json before using preset questions.")
                result = {"objectives": {key: obj.question if args.brief else vars(obj) for key, obj in OBJECTIVES.items()}}
        elif args.command == "inspect":
            result = _inspect(args.case_dir, args.input)
        elif args.command == "flag-defect":
            close = FinanceClose(args.case_dir)
            issue = _defect(args.module, args.role, args.reason)
            append_journal_entry(close.case, {"action": "defect", "tool": "finance_department.py",
                                             "defects": [issue], "status": "repair_first",
                                             "summary": f"{args.role} requested repair of {args.module}."})
            result = {"repair_first": [issue]}
        elif args.command == "history":
            case = workspace_output_path(args.case_dir)
            from finance_handoff import _read

            manifest = _read(case / "evidence-manifest.json", case)
            meta = manifest["case_meta"]
            tracked = bool(meta.get("review_scope") and resolve_case_store_settings(manifest)[0])
            if tracked:
                close = FinanceClose(case)
                result = department_history(close.case, close.company, close.scope, brief=args.brief, roles=args.role)
            else:
                result = {"status": "not_tracked", "period": meta["period"], "roles": {},
                          "next": "Confirm scope before crediting a monthly department review."}
            if not args.role or not tracked:
                result["investigations"] = investigations(case, brief=args.brief)
            if args.records:
                result["unregistered"] = _unregistered(case, manifest, args.records, args.brief)
        elif args.command == "coverage":
            close = FinanceClose(args.case_dir, args.plan)
            overrides = review_intervals(args.review_every)
            result = coverage(close, args.days, overrides)
            batch = result["run_modules"] if args.batch_size is None else _batch(result, args.batch_size)
            if args.until_blocked and args.batch_size is None:
                batch = _batch(result, 3)
            result["next_batch"] = batch
            if args.until_blocked:
                runs = []
                attempted: set[str] = set()
                while batch:
                    intervals = {name: result["review_days"][name] for name in batch}
                    runs.append(_receipt_index(department(close, [], batch, preview=False, review_days=intervals)))
                    attempted.update(batch)
                    close = FinanceClose(args.case_dir, args.plan)
                    result = coverage(close, args.days, overrides)
                    available = [name for name in result["run_modules"] if name not in attempted]
                    batch = _batch({**result, "run_modules": available}, args.batch_size or 3)
                result.update(runs=runs, next_batch=[], still_due=result["run_modules"],
                              remaining=result["run_modules"], review_complete=False,
                              next="Resolve outstanding checks and gaps. Then challenge findings and finish the CFO review with quick_answer.py.")
            elif args.run_due and batch:
                intervals = {name: result["review_days"][name] for name in batch}
                executed = department(close, [], batch, preview=False, review_days=intervals)
                result["run"] = _receipt_index(executed)
                after = coverage(FinanceClose(args.case_dir, args.plan), args.days, overrides)
                result["remaining"] = after["run_modules"]
                result["next_batch"] = after["run_modules"] if args.batch_size is None else _batch(after, args.batch_size)
                result["improvements"] = after["improvements"]
                result["repair_first"] = after["repair_first"]
                result["still_due"] = [name for name in batch if name in after["run_modules"]]
        else:
            close = FinanceClose(args.case_dir, args.plan, run_key=args.run_key)
            if args.command == "run" and args.repair_ref:
                if (len(args.module) != 1 or args.role or args.objective or args.run_key
                        or close.holds.get(args.module[0], {}).get("ref") != args.repair_ref):
                    raise FinDataError("Use the current repair reference with only its affected module.")
                close.repair_ref = args.repair_ref
            if args.run_key and args.command == "run" and (close.directory / "department.json").exists():
                raise FinDataError("This workflow revision has a saved receipt. Resume it through finance operations.")
            result = department(close, args.role, args.module, preview=args.command == "plan", objectives=args.objective,
                                inquiry=inquiry_fields(vars(args)), plan=args.plan)
            if args.command == "run" and args.brief:
                result = _receipt_index(result)
        print(json.dumps(result, ensure_ascii=True))
    except (CaseError, FinDataError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
