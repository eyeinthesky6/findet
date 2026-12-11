#!/usr/bin/env python3
"""Run a scoped monthly finance close from an agent's confirmed evidence plan."""

from __future__ import annotations

import argparse
import calendar
import json
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path
from typing import Any
from uuid import uuid4

from case_manager import CaseError, append_journal_entry, check_safe_private_dir, read_check_receipt, read_json, resolve_case_store_settings
from checks.gst_reconcile import load_gstr2b_records
from finance_decisions import FinanceDecisions
from finmath import FinDataError, atomic_write_text, load_records, workspace_output_path
from incidents import active_finding
from jurisdictions import normalize_review_scope, review_scope_match


@dataclass(frozen=True)
class Module:
    command: str
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()
    options: tuple[str, ...] = ()
    scoped: bool = True


MODULES = {
    "bank_to_books": Module("bank-close", ("bank_statement", "cash_book", "close_balances"),
                            ("vouchers", "timing_items", "previous_close"), scoped=False),
    "cash": Module("bank-register", ("bank_statements", "owned_accounts", "statement_controls"),
                   options=("positive_means",), scoped=False),
    "supplier_payments": Module("match", ("invoices", "payments")),
    "supplier_controls": Module("process-gaps", ("payments", "invoices", "approvals"),
                               ("purchase_orders", "receipts", "approval_evidence", "compensating_controls")),
    "collections": Module("collections-close", ("ar_invoices", "ar_receipts", "receipt_allocations", "bank_credits")),
    "customer_controls": Module("ar-close", ("ar_invoices", "ar_receipts"), ("ar_credit_notes",)),
    "payroll": Module("payroll", ("payroll_register", "bank_payments"), ("prior_payroll", "challans", "fnf")),
    "inventory": Module("treasury-audit", ("inventory",)),
    "controller": Module("controller", ("trial_balance", "pnl", "balance_sheet"), ("prior_trial_balance",)),
    "purchase_gst": Module("gst-itc", ("books", "gstr2b"), ("receipt_evidence",), scoped=False),
    "sales_gst": Module("tax-crossfile", ("sales_register", "gstr1", "gstr3b")),
    "tds": Module("tax-crossfile", ("books_tds", "portal_26as"), ("tds_challans",)),
    "budget": Module("fpa-audit", ("budget", "actual"), options=("variance_pct", "min_variance_amount")),
    "profitability": Module("profitability", ("profitability_entries", "profitability_controls"), ("shared_allocations",)),
    "forecast": Module("cfo-cashflow", (), ("input", "open_invoices"), options=("min_cash_buffer",)),
}
_INAPPLICABLE = {"payroll", "inventory", "purchase_gst", "sales_gst", "tds", "budget", "supplier_controls", "profitability"}
_BRIEF_INPUTS = ("pnl", "ar_ap")


def _object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise FinDataError(f"{label} must be an object.")
    return value


def _only_keys(value: dict[str, Any], keys: tuple[str, ...], label: str) -> None:
    if extra := value.keys() - set(keys):
        raise FinDataError(f"Unknown {label} field(s): {', '.join(sorted(extra))}.")


def _period_bounds(period: str) -> tuple[date, date]:
    try:
        beginning = date.fromisoformat(f"{period}-01")
    except ValueError as exc:
        raise FinDataError("Use a calendar month (YYYY-MM) as the case reporting period.") from exc
    return beginning, beginning.replace(day=calendar.monthrange(beginning.year, beginning.month)[1])


def _run(script: str, *args: str | Path) -> tuple[dict[str, Any], int]:
    result = subprocess.run(  # nosec B603 - executable and script are fixed local tools
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve().with_name(script)), *map(str, args)],
        capture_output=True, encoding="utf-8", check=False,
    )
    for message in (result.stdout, result.stderr):
        try:
            obj = json.loads(message)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj, result.returncode
    return {"error": f"{script} exited with code {result.returncode} without a structured result."}, result.returncode or 2


class FinanceClose:
    def __init__(self, case: Path, plan_path: Path) -> None:
        self.case = workspace_output_path(case)
        manifest = read_json(self.case / "evidence-manifest.json")
        meta = manifest.get("case_meta") or {}
        self.scope = normalize_review_scope(meta.get("review_scope"))
        if self.scope["jurisdiction"] != "IN" or self.scope["period"] != meta.get("period"):
            raise FinDataError("Initialize this case with an India review scope and the same case month.")
        self.beginning, self.ending = _period_bounds(self.scope["period"])
        self.store, self.company = resolve_case_store_settings(manifest)
        if not self.store:
            raise FinDataError("Use the company's shared local store when initializing the case for recurring closes.")
        self.roots = [Path(root).expanduser().resolve() for root in manifest.get("authorized_roots", [])]
        self.working = workspace_output_path("working", self.case)
        self.roots.append(self.working)
        self.plan_path = self._input(plan_path)
        self.plan = _object(read_json(self.plan_path), "Close plan")
        _only_keys(self.plan, ("modules", "brief"), "close plan")
        self.modules = _object(self.plan.get("modules", {}), "Close modules")
        _only_keys(self.modules, tuple(MODULES), "module")
        self.brief_inputs = self._files(_object(self.plan.get("brief", {}), "Brief inputs"), _BRIEF_INPUTS)
        self.directory = workspace_output_path(f"working/finance-close/{uuid4().hex}", self.case)
        check_safe_private_dir(self.directory, allow_non_private=bool(meta.get("allow_non_private_dir")))
        self.case_args = ["--case-dir", str(self.case)]
        self.write_args = ["--allow-non-private-dir"] if meta.get("allow_non_private_dir") else []
        self.receipts: dict[str, Path] = {}
        self.completed: dict[str, Path] = {}

    def _input(self, raw: str | Path) -> Path:
        path = Path(raw).expanduser()
        path = (path if path.is_absolute() else self.case / path).resolve()
        if not any(path.is_relative_to(root) for root in self.roots) or not path.is_file():
            raise FinDataError(f"Use an existing file in the authorized source roots or case working directory: {path.name}.")
        return path

    def _files(self, files: dict[str, Any], keys: tuple[str, ...]) -> dict[str, list[Path]]:
        _only_keys(files, keys, "input")
        result = {}
        for key, value in files.items():
            values = value if key == "bank_statements" and isinstance(value, list) else [value]
            if not values or any(not isinstance(path, str) or not path.strip() for path in values):
                raise FinDataError(f"Supply a valid path for {key}.")
            result[key] = [self._input(path) for path in values]
        return result

    def _require_rows(self, path: Path, scope: dict[str, str] | None = None, *, gst_portal: bool = False) -> None:
        rows = load_gstr2b_records(path) if gst_portal else load_records(path)
        wanted = scope if scope is not None else {key: value for key, value in self.scope.items() if key != "registration_id"}
        if not rows or any(review_scope_match(row, wanted) != "included" for row in rows):
            raise FinDataError(f"Prepare {path.name} with confirmed rows for this exact review scope.")

    def _verify_special_scope(self, command: str, files: dict[str, list[Path]], scope: dict[str, str]) -> None:
        if command == "bank-close":
            controls = load_records(files["close_balances"][0])
            if len(controls) != 1 or any(str(controls[0].get(field) or "") != value for field, value in {
                "entity_id": self.scope["entity_id"], "currency": self.scope["currency"],
                "period_from": self.beginning.isoformat(), "period_through": self.ending.isoformat(),
            }.items()):
                raise FinDataError("Bank close controls must match this entity, currency and full calendar month.")
        elif command == "bank-register":
            for key, paths in files.items():
                for path in paths:
                    rows = load_records(path)
                    if not rows or any(row.get("entity_id") != self.scope["entity_id"] or (
                        key != "owned_accounts" and row.get("currency") != self.scope["currency"]
                    ) for row in rows):
                        raise FinDataError(f"Confirm the bank entity and currency in {path.name}.")
        elif command == "gst-itc":
            for key, paths in files.items():
                self._require_rows(paths[0], scope, gst_portal=key == "gstr2b")

    def checked_cash(self) -> str | None:
        if "cash" not in self.completed:
            return None
        result = read_json(self.completed["cash"])
        if result["coverage_limitations"]:
            return None
        return result["cash_register_review"]["bank_closing_by_currency"].get(self.scope["currency"])

    def run_module(self, name: str, spec: Module, raw: Any, index: int = 0) -> dict[str, Any]:
        config = _object(raw, name)
        _only_keys(config, ("inputs", "options", "prior_period", "history_periods", "not_applicable", "registration_id", "previous_case_dir"), name)
        if "not_applicable" in config:
            reason = config["not_applicable"]
            if name not in _INAPPLICABLE or len(config) != 1 or not isinstance(reason, str) or not reason.strip():
                raise FinDataError(f"Supply a reason for inapplicability for an optional module ({name}).")
            return {"status": "not_applicable", "reason": reason.strip()}
        raw_files = _object(config.get("inputs", {}), f"{name} inputs")
        if missing := [key for key in spec.required if key not in raw_files]:
            return {"status": "waiting_for_evidence", "missing": missing}
        files = self._files(raw_files, spec.required + spec.optional)
        options = _object(config.get("options", {}), f"{name} options")
        _only_keys(options, spec.options, "option")
        flags = [flag for key, paths in files.items() for path in paths for flag in ("--" + key.replace("_", "-"), str(path))]
        for key, value in options.items():
            if not isinstance(value, str) or not value or value.startswith("--"):
                raise FinDataError(f"Supply a string value for {key}.")
            flags.append(f"--{key.replace('_', '-')}={value}")
        if name in {"cash", "inventory", "purchase_gst", "forecast"}:
            flags.extend(("--as-of-date", self.ending.isoformat()))
        if name == "cash" and "positive_means" not in options:
            return {"status": "waiting_for_evidence", "missing": ["positive_means"]}
        if name == "controller" and (cash := self.checked_cash()) is not None:
            flags.extend(("--bank-closing-cash", cash))
        if "previous_case_dir" in config:
            previous_case = config["previous_case_dir"]
            if name != "bank_to_books" or not isinstance(previous_case, str) or not previous_case.strip() or "previous_close" not in files:
                raise FinDataError("Use previous_case_dir with a saved previous_close for bank-to-books.")
            flags.extend(("--previous-case-dir", str(workspace_output_path(previous_case))))
        scope = {key: value for key, value in self.scope.items() if key != "registration_id"}
        if name in {"purchase_gst", "sales_gst", "tds"}:
            registration = config.get("registration_id", self.scope.get("registration_id") if name != "tds" else None)
            if not registration:
                return {"status": "waiting_for_evidence", "missing": ["confirmed filing registration"]}
            scope = normalize_review_scope({**scope, "registration_id": registration})
        elif "registration_id" in config:
            raise FinDataError("Specify a filing registration for a tax module only.")
        periods = {key: config[key] for key in ("prior_period", "history_periods") if key in config}
        use_scoped_command = spec.scoped
        using_register = name == "forecast" and "cash" in self.completed and "input" not in files
        if using_register:
            if "open_invoices" in files:
                self._require_rows(files["open_invoices"][0])
            flags.extend(("--cash-register", str(self.completed["cash"])))
            use_scoped_command = False
        if name == "forecast" and not using_register and not files:
            return {"status": "waiting_for_evidence", "missing": ["bank register or scoped cash history / open items"]}
        if use_scoped_command:
            flags.extend(("--scope-json", json.dumps({**scope, **periods})))
        else:
            if periods:
                raise FinDataError(f"History-period options are unavailable for this {name} evidence path.")
            self._verify_special_scope(spec.command, files, scope)
        key = f"{name}-{index}" if index else name
        output = self.directory / f"{key}.json"
        result, code = _run("verify_checks.py", spec.command, *self.case_args, *self.write_args, *flags,
                            "--default-currency", self.scope["currency"], "--out", output, "--force-rerun",
                            "--max-stdout-findings", "1")
        if code:
            return {"status": "error", "reason": result.get("error", f"{spec.command} exited with code {code}.")}
        result, receipt = read_check_receipt(str(output), str(self.case), spec.command)
        self.receipts[key] = output
        gaps = result.get("coverage_limitations", [])
        status = "waiting_for_evidence" if result.get("scope_state") == "blocked" else "needs_review" if gaps else "checked"
        if result.get("scope_state") != "blocked":
            self.completed[key] = output
        module = {"status": status, "receipt": receipt, "findings": len(result.get("findings", [])),
                  "coverage": [{"kind": gap.get("kind"), "detail": gap.get("detail")} for gap in gaps]}
        if "profitability" in result:
            module["profitability"] = result["profitability"]
        return module

    def record_module_task(self, name: str, result: dict[str, Any]) -> dict[str, Any]:
        title = f"Review {name.replace('_', ' ')} for {self.scope['period']}"
        runs = result.get("accounts", [result])
        needs_review = result["status"] not in {"checked", "not_applicable"} or any(item.get("findings") for item in runs)
        detail = "Review the findings and evidence in the monthly finance pack."
        if missing := next((item.get("missing") for item in runs if item.get("missing")), None):
            detail = "Get " + ", ".join(missing) + "."
        elif coverage := next((item.get("coverage") for item in runs if item.get("coverage")), None):
            detail = coverage[0].get("detail") or detail
        flags = ("--status", "blocked", "--blocker", detail) if needs_review else ("--status", "done", "--outcome", "Check completed for the supplied scope.")
        data, code = _run("case_manager.py", "upsert-task", *self.case_args, "--id", f"finance-close-{name}", "--title", title, *flags)
        return {"status": "error", "reason": data.get("error", "Could not save close task.")} if code else {}

    def build_brief(self) -> dict[str, Any]:
        flags: list[str] = []
        for name, paths in self.brief_inputs.items():
            self._require_rows(paths[0])
            flags.extend(("--" + name.replace("_", "-"), str(paths[0])))
        if self.checked_cash() is not None:
            flags.extend(("--bank-register", str(self.completed["cash"])))
        if "forecast" in self.completed:
            flags.extend(("--cashflow-json", str(self.completed["forecast"])))
        output = self.directory / "cfo.json"
        if not flags:
            return {"status": "waiting_for_evidence", "missing": ["mapped P&L, working capital, or checked cash"]}
        result, code = _run("cfo_brief.py", *self.case_args, *flags, "--company-id", self.company,
                            "--entity", self.scope["entity_id"], "--period", self.scope["period"],
                            "--currency", self.scope["currency"], "--period-days", str(self.ending.day), "--out", output)
        if code:
            return {"status": "error", "reason": result.get("error", "The CFO brief could not be built.")}
        brief = self.directory / "cfo-brief.md"
        atomic_write_text(brief, result["markdown"])
        append_journal_entry(self.case, {"action": "analysis", "tool": "cfo_brief.py",
                                        "inputs": [str(path) for paths in self.brief_inputs.values() for path in paths],
                                        "outputs": {"out_file": str(output), "snapshot_version": result["snapshot_version"]}})
        return {"status": "needs_review" if result["limitations"] else "checked", "file": str(output), "markdown": str(brief),
                "snapshot_version": result["snapshot_version"], "next_input": result["next_smallest_input"]}

    def run(self, selected: list[str]) -> dict[str, Any]:
        output = self.directory / "close.json"
        pack: dict[str, Any] = {"status": "running", "scope": self.scope, "company_id": self.company,
                               "file": str(output), "modules": {}, "task_errors": {}}

        def checkpoint() -> None:
            atomic_write_text(output, json.dumps(pack, ensure_ascii=False, indent=2) + "\n")

        checkpoint()
        for name, spec in MODULES.items():
            if selected and name not in selected:
                continue
            try:
                raw = self.modules.get(name, {})
                if name in {"bank_to_books", "purchase_gst", "sales_gst", "tds"} and isinstance(raw, list) and raw:
                    accounts = []
                    for index, control in enumerate(raw, 1):
                        try:
                            accounts.append(self.run_module(name, spec, control, index))
                        except (CaseError, FinDataError, OSError, ValueError) as exc:
                            accounts.append({"status": "error", "reason": str(exc)})
                    state = next((s for s in ("error", "waiting_for_evidence", "needs_review")
                                  if any(account["status"] == s for account in accounts)), "checked")
                    module = {"status": state, "accounts": accounts}
                else:
                    module = self.run_module(name, spec, raw)
            except (CaseError, FinDataError, OSError, ValueError) as exc:
                module = {"status": "error", "reason": str(exc)}
            pack["modules"][name] = module
            if task_error := self.record_module_task(name, module):
                pack["task_errors"][name] = task_error
            checkpoint()

        try:
            followthrough = FinanceDecisions(self.case)
            business_lines = pack["modules"].get("profitability", {})
            if business_lines.get("status") == "checked":
                followthrough.propose_profitability_reviews(business_lines["profitability"], business_lines["receipt"])
            pack["decision_followthrough"] = {"status": "checked", "items": followthrough.snapshot()}
        except (CaseError, FinDataError, OSError, ValueError, sqlite3.Error) as exc:
            pack["task_errors"]["decision_followthrough"] = {"status": "error", "reason": str(exc)}
            pack["decision_followthrough"] = {"status": "error", "items": []}

        triage_failure: dict[str, Any] | None = None
        if self.receipts:
            triage_flags = [arg for path in self.receipts.values() for arg in ("--input", str(path))]
            result, code = _run("triage.py", *self.case_args, *triage_flags, "--playbook", "monthly-founder-review")
            if code:
                triage_failure = result
        resume, code = _run("case_manager.py", "resume", *self.case_args, "--json")
        if code:
            pack["task_errors"]["resume"] = resume.get("error", "Could not synchronize the close with company memory.")
        try:
            pack["cfo_brief"] = self.build_brief()
        except (CaseError, FinDataError, OSError, ValueError) as exc:
            pack["cfo_brief"] = {"status": "error", "reason": str(exc)}
        if triage_failure is not None:
            pack["report"] = {"status": "failed", "review": triage_failure}
        elif self.receipts:
            report = self.directory / "case-report.md"
            result, code = _run("case_manager.py", "report", *self.case_args, *self.write_args, "--out", report)
            if not code:
                result, code = _run("review_report.py", *self.case_args, "--report", report, "--markdown-only", "--allow-open-tasks")
            pack["report"] = {"status": "failed" if code else "reviewed", "file": str(report) if report.is_file() else None,
                              "review": result}
        report_passed = pack.get("report", {}).get("status") == "reviewed"
        all_modules_checked = not selected and all(m["status"] in {"checked", "not_applicable"} for m in pack["modules"].values())
        findings = read_json(self.case / "findings.json").get("findings", [])
        pack["open_findings"] = sum(1 for finding in findings if active_finding(finding))
        pack["status"] = "ready_for_finance_review" if (
            report_passed and not pack["report"]["review"].get("warnings") and not pack["task_errors"]
            and all_modules_checked and not pack["open_findings"] and pack["cfo_brief"]["status"] == "checked"
        ) else "open"
        management = self.directory / "management-pack.md"
        pack["management_pack"] = str(management)
        atomic_write_text(management, render_management_pack(pack))
        checkpoint()
        return pack


def render_management_pack(pack: dict[str, Any]) -> str:
    def cell(value: str | None) -> str:
        return escape(" ".join(value.split())).replace("|", "&#124;").replace("[", "&#91;").replace("`", "&#96;") if value else "—"

    labels = {"waiting_for_evidence": "Waiting for evidence", "needs_review": "Needs review", "checked": "Checked",
              "not_applicable": "Not applicable", "error": "Could not run"}
    lines = [f"# Monthly finance review for {pack['scope']['period']}", "",
             "Ready for finance review." if pack["status"] == "ready_for_finance_review" else "The close has open work.", "",
             "| Module | Status | Findings to review |", "| --- | --- | ---: |"]
    for name, module in pack["modules"].items():
        count = sum(item.get("findings", 0) for item in module.get("accounts", [module]))
        label = labels[module["status"]]
        lines.append(f"| {name.replace('_', ' ').capitalize()} | {label} | {count if 'receipt' in module or 'accounts' in module else '—'} |")
    profitability = pack["modules"].get("profitability", {}).get("profitability")
    if profitability:
        lines.extend(("", f"## Business-line profit ({profitability['currency']})", ""))
        if profitability["status"] == "reconciled":
            lines.extend(("| Business line | Revenue | Direct contribution | Allocated costs | Operating profit | Margin |",
                          "| --- | ---: | ---: | ---: | ---: | ---: |"))
            for line in profitability["lines"]:
                values = [line["business_line"], line["observed_entries"]["revenue"], line["direct_contribution"],
                          line["allocated_shared_cost"], line["operating_profit"], line["operating_margin_pct"]]
                lines.append("| " + " | ".join(cell(value) for value in values) + " |")
        else:
            lines.append("Confirm the company totals, line assignments and approved shared expenses before using line margins.")
    followthrough = pack["decision_followthrough"]
    lines.extend(("", "## Decision follow-through", ""))
    if followthrough["status"] == "error":
        lines.append("The decision register could not be read. See the open work for details.")
    elif followthrough["items"]:
        lines.extend(("| Decision | Owner role | Due | Status | Next step or outcome |", "| --- | --- | --- | --- | --- |"))
        for item in followthrough["items"]:
            status = item["status"].capitalize() + (" (overdue)" if item["overdue"] else "")
            detail = item["action"] if item["status"] in {"proposed", "accepted"} else item["outcome"]
            values = [item["title"], item["owner_role"], item["due_date"], status, detail]
            lines.append("| " + " | ".join(cell(value) for value in values) + " |")
    else:
        lines.append("There are no open decisions or outcomes recorded for this month.")
    lines.extend(("", "[Module evidence and open work](close.json)"))
    if pack.get("report", {}).get("status") == "reviewed":
        lines.append("[Reviewed case findings and tasks](case-report.md)")
    if pack["cfo_brief"].get("file"):
        lines.append("[CFO brief, scoped figures and next action](cfo-brief.md)")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-dir", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path, help="Confirmed close evidence plan, relative to the case or absolute.")
    parser.add_argument("--module", action="append", choices=tuple(MODULES), default=[], help="Run selected modules for an interim close.")
    args = parser.parse_args(argv)
    try:
        result = FinanceClose(args.case_dir, args.plan).run(args.module)
    except (CaseError, FinDataError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
