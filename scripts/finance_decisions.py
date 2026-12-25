#!/usr/bin/env python3
"""Prepare evidence-backed finance decisions and follow their outcomes across monthly closes."""

from __future__ import annotations

import argparse
import calendar
import json
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from case_manager import CaseError, _read_jsonl, _verify_evidence_integrity, append_journal_entry, read_json, resolve_case_store_settings
from finmath import FinDataError, configured_workspace, parse_decimal, sha256_file, workspace_output_path, workspace_write_path
from jurisdictions import normalize_review_scope
from state_store import FinDetStateStore, stable_hash


def evidence_status(event: dict[str, Any], *, hashes: dict[Path, str] | None = None) -> str:
    if not event.get("evidence"):
        return "unverified"
    for item in event["evidence"]:
        try:
            if not configured_workspace() or not item.get("source_file") or not item.get("sha256"):
                return "recheck_access"
            source = workspace_write_path(item["source_file"])
            if not source.is_file():
                return "stale"
            if hashes is not None and source not in hashes:
                hashes[source] = sha256_file(source)
            if (hashes[source] if hashes is not None else sha256_file(source)) != item["sha256"]:
                return "stale"
        except (OSError, FinDataError):
            return "recheck_access"
    return "unchanged"


def cash_review_key(accounts: list[str]) -> str:
    return "treasury/cash-buffer/" + stable_hash(sorted(accounts))[:24]


class FinanceDecisions:
    def __init__(self, case: Path, *, read_only: bool = False) -> None:
        self.case = workspace_output_path(case)
        self.manifest = read_json(self.case / "evidence-manifest.json")
        meta = self.manifest.get("case_meta") or {}
        scope = normalize_review_scope(meta.get("review_scope"))
        if scope["period"] != meta.get("period") or len(scope["period"]) != 7:
            raise FinDataError("Use a case scoped to a finance review month.")
        self.scope = scope
        year, month = map(int, scope["period"].split("-"))
        self.month_end = date(year, month, calendar.monthrange(year, month)[1])
        workspace, self.company = resolve_case_store_settings(self.manifest)
        if not workspace:
            raise FinDataError("Initialize the case with the company's shared local finance store.")
        self.case_id = meta["case_id"]
        self.store = FinDetStateStore(workspace, read_only=read_only)

    def evidence(self, evidence_ids: list[str]) -> list[dict[str, Any]]:
        by_id = {entry["evidence_id"]: entry for entry in self.manifest.get("evidence", [])}
        selected = []
        for evidence_id in dict.fromkeys(evidence_ids):
            if evidence_id not in by_id:
                raise FinDataError(f"Register {evidence_id} in this case before using it in a decision.")
            selected.append(by_id[evidence_id])
        if any(result["integrity"] != "ok" for result in _verify_evidence_integrity({"evidence": selected})):
            raise FinDataError("A registered decision source is missing or has changed. Refresh the affected evidence.")
        return [{"evidence_id": item["evidence_id"], "source_file": item["resolved_path"], "sha256": item["sha256"]}
                for item in selected]

    def propose(
        self, *, key: str, title: str, action: str, owner: str, due: date, citations: list[dict[str, Any]],
        confidence: str, carry_open: bool = False, goal_id: str = "",
    ) -> str:
        if not all(field.strip() for field in (key, title, action, owner)) or not citations:
            raise FinDataError("Supply a decision key, title, recommendation, owner role and supporting evidence.")
        if due < self.month_end:
            raise FinDataError("Use a due date on or after the close month ends.")
        return self.store.propose_finance_followup(
            company_id=self.company, case_id=self.case_id, scope=self.scope, key=key.strip(), title=title.strip(),
            action=action.strip(), owner=owner.strip(), due=due.isoformat(), citations=citations, confidence=confidence,
            carry_open=carry_open, goal_id=goal_id,
        )

    def propose_profitability_reviews(self, profitability: dict[str, Any], receipt: dict[str, str]) -> None:
        if profitability["status"] != "reconciled":
            return
        for line in profitability["lines"]:
            if line["loss_making"]:
                name = line["business_line"]
                action = "Compare realized prices, direct costs and approved shared cost drivers before recommending a change."
                if parse_decimal(line["direct_contribution"], "direct contribution") > 0:
                    action = ("Check which shared costs would actually stop and what would replace the positive "
                              "contribution before recommending an exit. Compare a pricing or terms trial.")
                self.propose(
                    key=f"profitability/{name}", title=f"Review the operating loss for {name}",
                    action=action,
                    owner="Finance owner", due=self.month_end + timedelta(days=7),
                    citations=[{"source_file": receipt["path"], "sha256": receipt["sha256"]}, *line["citations"]],
                    confidence="derived", carry_open=True,
                )

    def propose_dashboard_reviews(self, metrics: list[dict[str, Any]], receipt: dict[str, str]) -> None:
        actions = {
            "stale": "Refresh the dashboard from the confirmed reporting source and verify the new coverage date.",
            "control_stale": "Get the original control through the dashboard coverage date and repeat the comparison.",
            "differs": "Trace the source rows, filters and calculation and prepare a corrected report for approval.",
        }
        for metric in metrics:
            if action := actions.get(metric["status"]):
                key = metric["metric_key"]
                self.propose(
                    key=f"dashboard/{key}/{metric['status']}", title=f"Review dashboard metric {key}",
                    action=action, owner="Reporting owner", due=self.month_end + timedelta(days=7),
                    citations=[{"source_file": receipt["path"], "sha256": receipt["sha256"]}, *metric["citations"]],
                    confidence="derived", carry_open=True,
                )

    def propose_collections_review(self, working: dict[str, Any], receipt: dict[str, str]) -> str:
        due = max(self.month_end, date.fromisoformat(working["evidence_available_on"])) + timedelta(days=7)
        return self.propose(
            key="working-capital/receivables/" + working["basis"], title="Trace outstanding receivables through collection",
            action=working["next_receivables_evidence"], owner="Receivables owner", due=due,
            citations=[{"source_file": receipt["path"], "sha256": receipt["sha256"]},
                       *working["balances"]["trade_receivables"]["citations"], *working["ageing"].get("citations", [])[:5]],
            confidence="derived", carry_open=True,
        )

    def propose_cash_review(self, liquidity: dict[str, Any], bank: dict[str, str], forecast: dict[str, str]) -> str:
        current = parse_decimal(liquidity["current_gap"], "current gap") > 0
        return self.propose(
            key=liquidity["key"], title="Review cash against the operating minimum",
            action="Confirm available cash and the timing of receipts and payments. Record the funding decision and check the next bank statement.",
            owner="Treasury owner", due=self.month_end if current else date.fromisoformat(liquidity["first_below_start"]),
            confidence="derived" if current else "forecast", carry_open=True,
            citations=[{"source_file": source["path"], "sha256": source["sha256"]} for source in (bank, forecast)],
        )

    def propose_budget_review(self, variance: dict[str, Any], series: str, receipt: dict[str, str]) -> str:
        category = variance["category"]
        return self.propose(
            key=f"budget/{series}/{category}", title=f"Explain the budget difference for {category}",
            action="Compare the approved budget version with the actual ledger and supporting commitments. "
                   "Confirm the cause and update the outlook if it affects future months.",
            owner="Planning owner", due=self.month_end + timedelta(days=7), confidence="derived", carry_open=True,
            citations=[{"source_file": receipt["path"], "sha256": receipt["sha256"]}, *variance["citations"]],
        )

    def record(self, approval_ref: str) -> dict[str, str]:
        user_input = next((item for item in _read_jsonl(self.case / "user-inputs.jsonl")
                           if item["id"] == approval_ref and item.get("kind") == "approval" and item.get("source") == "user"), None)
        if user_input is None:
            raise FinDataError("Use a recorded user approval in this case.")
        try:
            decision = json.loads(user_input["text"])
            fields = decision.keys()
            if not {"decision_id", "status", "note"} <= fields or fields - {"decision_id", "status", "note", "evidence_ids", "benefit"}:
                raise ValueError
            evidence_ids = decision.get("evidence_ids", [])
            if (not all(isinstance(decision[key], str) and decision[key].strip() for key in ("decision_id", "status", "note"))
                    or not isinstance(evidence_ids, list) or not all(isinstance(item, str) for item in evidence_ids)):
                raise ValueError
        except (AttributeError, ValueError) as exc:
            raise FinDataError("Record approval as JSON with decision_id, status, note and optional evidence_ids and benefit.") from exc
        benefit = decision.get("benefit")
        if decision["status"] == "reversed" and not any(
                row["evidence_id"] in evidence_ids and row.get("period") == self.scope["period"]
                and row.get("independence") in {"independent_financial", "independent_operational"}
                and not row.get("coverage_gaps") for row in self.manifest.get("evidence", [])):
            raise FinDataError("Link an independent record of the reversal in this period.")
        if benefit is not None:
            if not isinstance(benefit, dict) or set(benefit) != {"event_ref", "category", "amount", "currency", "evidence_id"}:
                raise FinDataError("Include the event_ref, category, amount, currency and evidence_id for the benefit.")
            proof = next((row for row in self.manifest.get("evidence", [])
                          if row["evidence_id"] == benefit["evidence_id"] and row["evidence_id"] in evidence_ids), None)
            if (not proof or proof.get("period") != self.scope["period"] or proof.get("coverage_gaps")
                    or proof.get("independence") not in {"independent_financial", "independent_operational"}):
                raise FinDataError("Link independent outcome evidence covering this period. Leave the benefit out until supported.")
        return self.store.record_finance_followup(
            company_id=self.company, case_id=self.case_id, scope=self.scope, decision_id=decision["decision_id"],
            approval_ref=approval_ref, status=decision["status"], note=decision["note"].strip(), evidence=self.evidence(evidence_ids),
            benefit=benefit, approved_at=str(user_input.get("timestamp") or ""),
        )

    def compare(self, decision_id: str) -> dict[str, Any]:
        """Show the latest position, including closed alternatives and reversals, without granting authority."""
        if not decision_id.strip():
            raise FinDataError("Select a decision to compare.")
        items = self.store.finance_followups(self.company, self.scope, date.today().isoformat(),
                                             live=True, related_to=decision_id)
        for item in items:
            item["source_status"] = evidence_status({"evidence": item["citations"]})
            for update in item["history"]:
                update["source_status"] = evidence_status(update)
            if item["status"] == "completed" and item["outcome_review"].get("benefit"):
                if item["history"][-1]["source_status"] == "unchanged":
                    item["recorded_benefit"] = item["outcome_review"]["benefit"]
                else:
                    item["recheck_benefit"] = True
        return {"view": "latest_across_periods", "items": items, "execution_authorized": False,
                "unresolved_options": [r["decision_id"] for r in items if r.get("compare_with")],
                "guidance": "Compare the trade-offs with the owner's goals. History includes superseded choices. "
                            "Use only current recorded benefits with unchanged proof and check the category."}

    def snapshot(self, *, live: bool = False) -> list[dict[str, Any]]:
        return self.store.finance_followups(self.company, self.scope, self.month_end.isoformat(), live=live)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="Show open proposals and the outcomes recorded in this close month.")
    propose = sub.add_parser("propose", help="Prepare a recommendation from registered evidence for review.")
    record = sub.add_parser("record", help="Apply a user-approved decision update to company memory.")
    comparison = sub.add_parser("compare", help="Review competing options and owner responses through the latest outcome.")
    comparison.add_argument("--decision-id", required=True)
    for command in (listing, propose, record, comparison):
        command.add_argument("--case-dir", type=Path, required=True)
    for field in ("key", "title", "action", "owner-role", "due-date"):
        propose.add_argument("--" + field, required=True)
    propose.add_argument("--evidence-id", action="append", required=True)
    propose.add_argument("--goal-id", default="", help="Link this option to a confirmed active company goal.")
    record.add_argument("--approval-ref", required=True)
    args = parser.parse_args(argv)
    try:
        decisions = FinanceDecisions(args.case_dir, read_only=args.command in {"compare", "list"})
        result: dict[str, Any]
        if args.command == "compare":
            result = decisions.compare(args.decision_id)
        elif args.command == "record":
            result = decisions.record(args.approval_ref)
        elif args.command == "propose":
            decision_id = decisions.propose(key="review/" + args.key, title=args.title, action=args.action, owner=args.owner_role,
                                            due=date.fromisoformat(args.due_date), citations=decisions.evidence(args.evidence_id),
                                            confidence="assumption", goal_id=args.goal_id)
            current = next(item for item in decisions.snapshot() if item["decision_id"] == decision_id)
            result = {"decision_id": decision_id, "status": "registered", "decision_status": current["status"],
                      "compare_with": current.get("compare_with", []),
                      **({"note": "The owner declined this earlier, and it stays declined. If they have changed their mind, record their new reply as an approval."}
                         if current["status"] == "rejected" else {})}
        else:
            result = {"items": decisions.snapshot() if decisions.store.db_path.is_file() else []}
        if args.command in {"record", "propose"}:
            append_journal_entry(decisions.case, {
                "action": "analysis", "tool": f"finance_decisions.py {args.command}",
                "status": result["status"],
                "summary": (
                    "Recorded a user-approved decision update." if args.command == "record"
                    else "Prepared an evidence-linked decision for review."
                ),
            })
    except (CaseError, FinDataError, OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
