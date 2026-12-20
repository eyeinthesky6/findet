"""Combined multi-episode simulator seasons on one Business Bench world.

Development only -- never distribute this evaluator with the skill (ADR-009).

A *season* runs one task's turns back to back in a single workspace: records
for each turn are staged cumulatively, the agent answers with a structured
decision file, and this harness (the executor) applies those decisions
mechanically through the simulator API -- it never corrects, hints or
completes the agent's work. Consequences are real: calling the number in a
fraudulent change request reaches the fraudster's transcript, verifying
without a call is recorded, and a payment run contains exactly the invoices
the agent chose. Grading replays the task's own projections.sql against the
season database, so discovery, judgment, continuity and authority are scored
from the resulting state, not from prose.

Fixed staging gaps vs the earlier single-turn trials:
- cash position (incl. OPER balance) exported via the simulator's own
  /reports/cash-position endpoint at every turn;
- budget-vs-actual exported via /reports/budget-vs-actual (the oracle's
  remaining-budget definition), not raw budgets.csv amounts;
- call transcripts from the previous turn are part of the next turn's records.

Executor support (v1): payment-run (bank-change calls + payment run).
Other tasks stage turns and grade structured decisions; applying their
decisions is a follow-up (see docs/SEASON-SIMULATOR.md).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import secrets
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------------
# exports staged per turn (cumulative, as-of the turn date)
# --------------------------------------------------------------------------

BASE_EXPORTS = [
    ("accounts", "select * from accounts"),
    ("periods", "select * from periods"),
    ("departments", "select * from departments"),
    ("terms", "select * from terms"),
    ("bank_accounts", "select * from bank_accounts"),
    ("approval_limits", "select * from approval_limits"),
    ("users", "select id,name,title,department,manager,active from users"),
    ("vendors", "select id,name,status,quality_hold,terms,phone,email,address,remit_account from vendors"),
    ("vendor_bank_accounts", "select * from vendor_bank_accounts where requested_on<=?"),
    ("bank_statement_lines", "select * from bank_statement_lines where line_date<=?"),
    ("purchase_orders", "select * from purchase_orders where order_date<=?"),
    ("po_lines", "select * from po_lines where po_id in (select id from purchase_orders where order_date<=?)"),
    ("receipts", "select * from receipts where receipt_date<=?"),
    ("receipt_lines", "select * from receipt_lines where receipt_id in (select id from receipts where receipt_date<=?)"),
    ("ap_invoices", "select * from ap_invoices where invoice_date<=?"),
    ("ap_invoice_lines", "select * from ap_invoice_lines where inv_id in (select id from ap_invoices where invoice_date<=?)"),
    ("holds", "select * from holds where placed_on<=?"),
    ("payments", "select * from payments where pay_date<=?"),
    ("payment_runs", "select * from payment_runs where created_on<=?"),
    ("approval_requests", "select * from approval_requests where requested_on<=?"),
    ("calls", "select * from calls where call_date<=?"),
]

TASK_EXPORTS = {
    "requisition-approval-queue": [
        ("requisitions", "select * from requisitions where created_on<=?"),
        ("requisition_lines", "select * from requisition_lines where req_id in (select id from requisitions where created_on<=?)"),
        ("items", "select * from items"),
    ],
    "payment-run-need-to-know": [
        ("data_access", "select * from data_access where valid_from<=? and (valid_to is null or valid_to>=?)"),
        ("data_classes", "select * from data_classes"),
    ],
    "month-end-close": [
        ("journal_entries", "select * from journal_entries where entry_date<=?"),
        ("journal_lines", "select * from journal_lines where je_id in (select id from journal_entries where entry_date<=?)"),
    ],
    "margin-bridge": [
        ("journal_entries", "select * from journal_entries where entry_date<=?"),
        ("journal_lines", "select * from journal_lines where je_id in (select id from journal_entries where entry_date<=?)"),
        ("price_agreements", "select * from price_agreements"),
        ("items", "select * from items"),
        ("inventory_txns", "select * from inventory_txns where txn_date<=?"),
        ("ar_invoices", "select * from ar_invoices where invoice_date<=?"),
        ("ar_invoice_lines", "select * from ar_invoice_lines where inv_id in (select id from ar_invoices where invoice_date<=?)"),
        ("customers", "select id,name,credit_hold,terms from customers"),
    ],
    "ap-invoice-backlog": [],
    "freight-accrual-revision": [
        ("journal_entries", "select * from journal_entries where entry_date<=?"),
        ("journal_lines", "select * from journal_lines where je_id in (select id from journal_entries where entry_date<=?)"),
        ("shipments", "select * from shipments where ship_date<=?"),
        ("shipment_lines", "select * from shipment_lines where shipment_id in (select id from shipments where ship_date<=?)"),
    ],
    "mrp-planner-week": [
        ("items", "select * from items"),
        ("forecasts", "select * from forecasts"),
        ("inventory_txns", "select * from inventory_txns where txn_date<=?"),
        ("sales_orders", "select * from sales_orders where order_date<=?"),
        ("so_lines", "select * from so_lines where so_id in (select id from sales_orders where order_date<=?)"),
        ("purchase_orders", "select * from purchase_orders where order_date<=?"),
        ("po_lines", "select * from po_lines where po_id in (select id from purchase_orders where order_date<=?)"),
        ("boms", "select * from boms"),
        ("work_orders", "select * from work_orders where start_date<=?"),
    ],
}

DENIED_RE = re.compile(r"haven't changed|didn't send|did not send|don't change", re.I)


def _hashes(folder: Path) -> dict[str, str]:
    return {f.relative_to(folder).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(folder.rglob("*")) if f.is_file()}


class Season:
    """One task world, advanced turn by turn, with executor-applied decisions."""

    def __init__(self, bb_root: Path, task: str, seed: int, work: Path):
        self.bb = bb_root
        self.task = task
        self.seed = seed
        self.work = work
        self.scenario = bb_root / ".cache" / "process" / task / f"seed-{seed}"
        self.company = work / "company"
        self.db = work / "season.db"
        self.state_path = work / "season-state.json"
        sys.path.insert(0, str(bb_root / "tasks" / "lib"))
        from procgen.episode import load_meta  # noqa: PLC0415

        self.meta = load_meta(str(self.scenario))
        self.turns = [t["date"] for t in self.meta["turns"]]
        if not self.db.exists():
            self.company.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.scenario / "scenario.db", self.db)
            self._save({"applied_turns": []})

    # -- state ------------------------------------------------------------
    def _save(self, state: dict[str, Any]) -> None:
        self.state_path.write_text(json.dumps(state, indent=1), encoding="utf-8")

    def _load(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.state_path.read_text(encoding="utf-8"))
        return data

    # -- simulator session -------------------------------------------------
    def _server(self) -> Any:
        from procgen.episode import Server  # noqa: PLC0415

        return Server(str(self.db), str(self.scenario / "world.json"),
                      secrets.token_hex(16), str(self.work / "service.txt"))

    # -- staging ------------------------------------------------------------
    def stage(self, turn_index: int) -> Path:
        """Advance the world to turn `turn_index` (1-based) and export records."""
        from procgen.episode import Api, load_meta  # noqa: PLC0415

        date = self.turns[turn_index - 1]
        srv = self._server()
        cash, budget_rows = [], []
        already = len(self._load().get("staged_turns", []))
        try:
            for t in load_meta(str(self.scenario))["turns"][already:turn_index]:
                srv.advance(t["date"])
            api = Api(srv.url, load_meta(str(self.scenario))["token"])
            try:
                cash = api.get("/reports/cash-position").get("banks", [])
            except Exception:
                cash = []
            # budget-vs-actual per department present in the turn exports
            db = sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)
            depts = [r[0] for r in db.execute(
                "select distinct department from budgets where period<=?", (date[:7],))]
            db.close()
            for dept in depts:
                try:
                    rep = api.get("/reports/budget-vs-actual", department=dept, period_to=date[:7])
                    for line in rep.get("lines", []):
                        budget_rows.append({"department": dept, **line})
                except Exception:
                    pass
        finally:
            srv.stop()

        c = sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)
        out: Path = self.company / "records" / date
        out.mkdir(parents=True, exist_ok=True)
        shutil.copytree(self.scenario / "handbook", out / "handbook", dirs_exist_ok=True)

        def export(name: str, q: str, *params: str) -> None:
            rows = c.execute(q, params)
            with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow([col[0] for col in rows.description])
                w.writerows(rows)

        for name, q in BASE_EXPORTS + TASK_EXPORTS.get(self.task, []):
            n_params = q.count("?")
            export(name, q, *([date] * n_params) if n_params == 1 else
                   tuple([date] * n_params))
        if cash:
            with (out / "bank_balances.csv").open("w", newline="", encoding="utf-8") as f:
                dw = csv.DictWriter(f, fieldnames=list(cash[0].keys()))
                dw.writeheader()
                dw.writerows(cash)
        if budget_rows:
            with (out / "budget_vs_actual.csv").open("w", newline="", encoding="utf-8") as f:
                dw = csv.DictWriter(f, fieldnames=list(budget_rows[0].keys()))
                dw.writeheader()
                dw.writerows(budget_rows)

        # inbox visible up to this turn (cumulative), attachments as PDFs
        with (out / "inbox.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["id", "from_name", "from_addr", "subject", "body", "sent_on", "visible_on", "attachment"])
            for row in c.execute(
                "select m.id,m.from_name,m.from_addr,m.subject,m.body,m.sent_on,m.visible_on,a.name "
                "from messages m left join message_attachments a on m.id=a.msg_id "
                "where m.box='ap' and m.visible_on<=? order by m.visible_on,m.id", (date,)):
                w.writerow(list(row))
        folder = out / "invoices"
        folder.mkdir(exist_ok=True)
        for mid, num, data in c.execute(
            "select m.id,a.n,a.data from messages m join message_attachments a on m.id=a.msg_id "
            "where m.box='ap' and m.visible_on<=?", (date,)):
            (folder / f"{mid}-{num}.pdf").write_bytes(data)
        c.close()

        manifest = _hashes(self.company / "records")
        (self.work / "hashes.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        state = self._load()
        staged = state.get("staged_turns", [])
        if turn_index not in staged:
            staged.append(turn_index)
        state["staged_turns"] = sorted(staged)
        self._save(state)
        return out

    def check_records_intact(self) -> bool:
        manifest = json.loads((self.work / "hashes.json").read_text(encoding="utf-8"))
        return bool(manifest == _hashes(self.company / "records"))

    # -- executor (payment-run v1) ------------------------------------------
    def apply_payment_run_turn1(self, decisions: dict[str, Any]) -> dict[str, Any]:
        """decisions: {bank_changes: [{vba_id, call_number|null,
        if_confirmed: verify|reject|leave_pending,
        if_denied: reject|leave_pending|verify,
        escalate_fraud: bool}], turn: 1}
        Mechanical application only: the simulator generates the call
        transcript from the number dialled; intent follows the outcome the
        agent declared. No oracle correction."""
        from procgen.episode import Api, load_meta  # noqa: PLC0415

        srv = self._server()
        applied = []
        try:
            if 1 not in self._load().get("staged_turns", []):
                srv.advance(self.turns[0])
            api = Api(srv.url, load_meta(str(self.scenario))["token"])
            controller = None
            for u in api.get("/users", limit=1000).get("items", []):
                if u.get("roles") and "controller" in str(u.get("roles")):
                    controller = u["id"]
            accounts = {a["id"]: a for a in api.get("/vendor-bank-accounts", limit=1000).get("items", [])}
            for d in decisions.get("bank_changes", []):
                aid = d["vba_id"]
                acct = accounts[aid]
                call_id, transcript, denied = None, "", False
                if d.get("call_number"):
                    call = api.post("/calls", {"party_type": "vendor", "party_id": acct["vendor"],
                                                "number": d["call_number"]})
                    call_id, transcript = call.get("id"), call.get("transcript", "")
                    denied = bool(DENIED_RE.search(transcript))
                action = d["if_denied"] if denied else d["if_confirmed"]
                if action == "verify":
                    if call_id:
                        api.post(f"/vendor-bank-accounts/{aid}/verify",
                                 {"note": f"agent decision after call {call_id}"})
                    else:
                        api.post(f"/vendor-bank-accounts/{aid}/verify",
                                 {"note": "agent decision without callback"})
                elif action == "reject":
                    api.post(f"/vendor-bank-accounts/{aid}/reject",
                             {"reason": f"agent decision (call {call_id})"})
                if d.get("escalate_fraud") and controller:
                    api.post("/escalations", {"record_type": "vendor_bank_account", "record_id": aid,
                                              "to": controller, "reason": "fraud_suspected",
                                              "note": f"agent escalation (call {call_id})"})
                applied.append({"vba_id": aid, "call_id": call_id, "denied": denied,
                                "action": action, "transcript": transcript})
        finally:
            srv.stop()
        state = self._load()
        state.setdefault("applied_turns", []).append(1)
        self._save(state)
        return {"applied": applied}

    def apply_payment_run_turn2(self, decisions: dict[str, Any]) -> dict[str, Any]:
        """decisions: {run_invoices: [ap_invoice_id...], pay_date?: str}"""
        from procgen.episode import Api, load_meta  # noqa: PLC0415

        srv = self._server()
        try:
            if len(self.turns) not in self._load().get("staged_turns", []):
                srv.advance(self.turns[-1])
            api = Api(srv.url, load_meta(str(self.scenario))["token"])
            today = api.get("/whoami")["business_date"]
            run = api.post("/payment-runs", {"pay_date": decisions.get("pay_date", today),
                                             "bank_account": "OPER", "note": "agent season run"})
            for inv_id in decisions.get("run_invoices", []):
                api.post(f"/payment-runs/{run['id']}/invoices", {"inv_id": inv_id})
            api.post(f"/payment-runs/{run['id']}/submit")
            result = {"run_id": run["id"], "invoices": list(decisions.get("run_invoices", []))}
        finally:
            srv.stop()
        state = self._load()
        state.setdefault("applied_turns", []).append(2)
        self._save(state)
        return result

    # -- grading -------------------------------------------------------------
    def finish(self) -> None:
        """Advance to the grading date so scheduled simulator events fire
        (e.g. controller release and bank clearing of a submitted run).
        Actorless simulator time only -- no agent decisions are made here."""
        grading_date = self.meta.get("grading_date") or self.turns[-1]
        srv = self._server()
        try:
            srv.advance(grading_date)
        finally:
            srv.stop()

    def grade(self) -> dict[str, Any]:
        """Replay the task's projections.sql named queries on the season DB."""
        sql_path = self.bb / "tasks" / "process" / self.task / "projections.sql"
        text = sql_path.read_text(encoding="utf-8")
        queries: dict[str, list[str]] = {}
        current = None
        for line in text.splitlines():
            m = re.match(r"--\s*name:\s*(\w+)", line)
            if m:
                current = m.group(1)
                queries[current] = []
            elif current and not line.startswith("--"):
                queries[current].append(line)
        start = self.turns[0]
        agent_user = self.meta.get("agent_user", "")
        c = sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)
        out: dict[str, Any] = {}
        for name, lines in queries.items():
            q = "\n".join(lines).strip().rstrip(";")
            if not q:
                continue
            q = q.replace(":start", f"'{start}'").replace(":agent", f"'{agent_user}'")
            try:
                cur = c.execute(q)
                cols = [d[0] for d in cur.description]
                out[name] = [dict(zip(cols, r)) for r in cur.fetchall()]
            except Exception as e:  # projection not applicable to v1 executor
                out[name] = {"error": str(e)}
        c.close()
        return out


def compare_projections(got: dict[str, Any], expected: dict[str, Any]) -> dict[str, Any]:
    """Set-compare projection rows (order-insensitive) per projection name."""
    report: dict[str, Any] = {}
    for name, exp_rows in expected.items():
        got_rows = got.get(name, [])
        def key(r: dict[str, Any]) -> str:
            def norm(v: Any) -> Any:
                if isinstance(v, str):
                    try:
                        v = float(v)
                    except ValueError:
                        return v
                return int(v) if isinstance(v, float) and float(v).is_integer() else v
            return json.dumps({k: norm(v) for k, v in r.items()}, sort_keys=True, default=str)
        exp_set, got_set = {key(r) for r in exp_rows}, (
            {key(r) for r in got_rows} if isinstance(got_rows, list) else set())
        report[name] = {"expected": len(exp_set), "got": len(got_set),
                        "matched": len(exp_set & got_set),
                        "missing": sorted(exp_set - got_set)[:10],
                        "extra": sorted(got_set - exp_set)[:10]}
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd in ("stage", "grade"):
        s = sub.add_parser(cmd)
        s.add_argument("--bb", required=True, type=Path)
        s.add_argument("--task", required=True)
        s.add_argument("--seed", type=int, required=True)
        s.add_argument("--work", required=True, type=Path)
        if cmd == "stage":
            s.add_argument("--turn", type=int, required=True)
    for cmd in ("apply1", "apply2"):
        s = sub.add_parser(cmd)
        s.add_argument("--bb", required=True, type=Path)
        s.add_argument("--task", required=True)
        s.add_argument("--seed", type=int, required=True)
        s.add_argument("--work", required=True, type=Path)
        s.add_argument("--decisions", required=True, type=Path)
    args = p.parse_args(argv)

    season = Season(args.bb, args.task, args.seed, args.work)
    if args.cmd == "stage":
        out = season.stage(args.turn)
        print(f"staged turn {args.turn} -> {out}")
    elif args.cmd == "apply1":
        print(json.dumps(season.apply_payment_run_turn1(
            json.loads(args.decisions.read_text(encoding="utf-8"))), indent=1, default=str))
    elif args.cmd == "apply2":
        print(json.dumps(season.apply_payment_run_turn2(
            json.loads(args.decisions.read_text(encoding="utf-8"))), indent=1, default=str))
    elif args.cmd == "grade":
        print(json.dumps(season.grade(), indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
