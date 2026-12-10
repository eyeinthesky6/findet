"""Focused tests for #30 process-gap intelligence and #30/#32 SQLite continuity state."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from checks.process_gaps import check_process_gaps  # noqa: E402
from finmath import FinDataError  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402
from triage import _build_title  # noqa: E402


class TestProcessGapsAndSqliteState(unittest.TestCase):
    def test_sparse_payments_only_marks_controls_not_assessable(self) -> None:
        res = check_process_gaps(
            payments=[
                {"file": "bank.csv", "row": 2, "payment_id": "P-1", "amount": "25000.00", "currency": "INR"},
            ],
        )
        self.assertEqual(res["findings"], [])
        self.assertEqual(len(res["coverage_limitations"]), 3)
        self.assertEqual(res["control_coverage"]["receipt_verified"], "not_assessable")
        self.assertEqual(res["control_coverage"]["approval_verified"], "not_assessable")

    def test_process_gaps_deduplicates_exposure_and_respects_compensating_control(self) -> None:
        # INV-1 triggers BOTH missing receipt AND same-actor approval/release,
        # but exposure must only be counted once (exposure_deduplicated=True on second finding).
        res = check_process_gaps(
            payments=[
                {"file": "pay.csv", "row": 2, "payment_id": "PAY-1", "invoice_ref": "INV-1", "date": "2026-03-10", "amount": "50000.00", "released_by": "alice@co.in", "currency": "INR"},
                {"file": "pay.csv", "row": 3, "payment_id": "PAY-2", "invoice_ref": "INV-2", "date": "2026-03-11", "amount": "30000.00", "released_by": "bob@co.in", "currency": "INR"},
            ],
            invoices=[
                {"file": "inv.csv", "row": 2, "invoice_id": "INV-1", "po_id": "PO-1", "amount": "50000.00", "currency": "INR"},
                {"file": "inv.csv", "row": 3, "invoice_id": "INV-2", "po_id": "PO-2", "amount": "30000.00", "currency": "INR"},
            ],
            purchase_orders=[
                {"file": "po.csv", "row": 2, "po_id": "PO-1", "currency": "INR"},
                {"file": "po.csv", "row": 3, "po_id": "PO-2", "currency": "INR"},
            ],
            receipts=[
                {"file": "grn.csv", "row": 2, "po_id": "PO-2", "grn_id": "GRN-2", "currency": "INR"},
            ],
            approvals=[
                {"file": "appr.csv", "row": 2, "invoice_id": "INV-1", "approved_by": "alice@co.in", "approved_date": "2026-03-09", "currency": "INR"},
                {"file": "appr.csv", "row": 3, "invoice_id": "INV-2", "approved_by": "cfo@co.in", "approved_date": "2026-03-15", "currency": "INR"},
            ],
        )
        kinds = [f["kind"] for f in res["findings"]]
        self.assertIn("process_gap_missing_independent_receipt", kinds)
        self.assertIn("process_gap_same_actor_approval_release", kinds)
        self.assertIn("process_gap_post_payment_approval", kinds)
        inv1_findings = [f for f in res["findings"] if "PAY-1" in f["calculation"]]
        self.assertEqual(len(inv1_findings), 2)
        self.assertEqual(sum(1 for f in inv1_findings if f["excess_amount"] is not None), 1)
        self.assertTrue(any(f["exposure_deduplicated"] for f in inv1_findings))
        for f in res["findings"]:
            self.assertNotIn(f["kind"], _build_title(f, f["id"]))

        # Documented small-team compensating control suppresses false SoD alert
        comp_res = check_process_gaps(
            payments=[
                {"file": "pay.csv", "row": 2, "payment_id": "PAY-1", "invoice_ref": "INV-1", "date": "2026-03-10", "amount": "50000.00", "released_by": "alice@co.in", "currency": "INR"},
            ],
            receipts=[{"file": "grn.csv", "row": 2, "invoice_id": "INV-1", "currency": "INR"}],
            approvals=[{"file": "appr.csv", "row": 2, "invoice_id": "INV-1", "approved_by": "alice@co.in", "approved_date": "2026-03-09", "currency": "INR"}],
            compensating_controls=[{"process_name": "purchase_to_pay", "verified": "true", "control_description": "Founder reviews bank statement weekly"}],
        )
        self.assertEqual(comp_res["findings"], [])
        self.assertEqual(comp_res["lookalikes_filtered"][0]["kind"], "compensating_control_recorded")

    def test_sqlite_state_store_continuity_cache_invalidation_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            orig_ws = os.environ.get("FINDET_WORKSPACE")
            os.environ["FINDET_WORKSPACE"] = str(root)
            try:
                # Reject outside workspace
                outside = root.parent / "outside_dir"
                with self.assertRaises(FinDataError):
                    FinDetStateStore(outside)

                store = FinDetStateStore(root / "state")
                self.assertEqual(store.schema_version(), 2)
                store.upsert_company(company_id="CO-A", name="Alpha Pvt Ltd", default_currency="INR", jurisdictions=["IN"])
                store.upsert_company(company_id="CO-B", name="Beta LLC", default_currency="USD", jurisdictions=["US"])
                store.register_case(company_id="CO-A", case_id="CASE-A1", case_dir=root / "case_a1", period="2026-03")

                out_file = root / "state" / "check_out.json"
                out_file.write_text('{"ok": true}', encoding="utf-8")
                import hashlib
                out_sha = hashlib.sha256(out_file.read_bytes()).hexdigest()

                store.register_source(
                    company_id="CO-A", case_id="CASE-A1", source_id="EV-1",
                    file_path=root / "bank.csv", sha256="hash_v1",
                )
                store.record_check_run(
                    company_id="CO-A", case_id="CASE-A1", check_name="duplicates",
                    check_version="1.6.0", input_hashes={"EV-1": "hash_v1"},
                    params={"tol": "1.00"}, policy_version_or_rules=[],
                    output_path=str(out_file), output_sha256=out_sha,
                )
                hit = store.lookup_reusable_check(
                    company_id="CO-A", case_id="CASE-A1", check_name="duplicates",
                    check_version="1.6.0", input_hashes={"EV-1": "hash_v1"},
                    params={"tol": "1.00"}, policy_version_or_rules=[],
                )
                self.assertIsNotNone(hit)

                # Changing source hash invalidates cached check run
                store.register_source(
                    company_id="CO-A", case_id="CASE-A1", source_id="EV-1",
                    file_path=root / "bank.csv", sha256="hash_v2",
                )
                miss = store.lookup_reusable_check(
                    company_id="CO-A", case_id="CASE-A1", check_name="duplicates",
                    check_version="1.6.0", input_hashes={"EV-1": "hash_v1"},
                    params={"tol": "1.00"}, policy_version_or_rules=[],
                )
                self.assertIsNone(miss)

                # Reopening a dismissed issue requires rationale and increments reopen_count
                store.upsert_issue_continuity(
                    company_id="CO-A", issue_key="dup:INV-1", case_id="CASE-A1",
                    status="dismissed", summary="Approved batch",
                )
                with self.assertRaises(FinDataError):
                    store.upsert_issue_continuity(
                        company_id="CO-A", issue_key="dup:INV-1", case_id="CASE-A2",
                        status="confirmed", summary="Reappeared with new bank evidence",
                    )
                reopened = store.upsert_issue_continuity(
                    company_id="CO-A", issue_key="dup:INV-1", case_id="CASE-A2",
                    status="confirmed", summary="Reappeared with new bank evidence",
                    reopen_rationale="New April bank debit shows second payment.",
                )
                self.assertEqual(reopened["reopen_count"], 1)

                # Company B remains strictly isolated from Company A
                ctx_b = store.load_control_context("CO-B")
                self.assertEqual(ctx_b["recent_cases"], [])
                self.assertEqual(ctx_b["open_issues_continuity"], [])
            finally:
                if orig_ws is None:
                    os.environ.pop("FINDET_WORKSPACE", None)
                else:
                    os.environ["FINDET_WORKSPACE"] = orig_ws

    def test_case_manager_state_sync_and_control_context_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            case_dir = root / "case_1"
            store_dir = root / "store"
            ev_dir = root / "ev"
            ev_dir.mkdir()
            src = ev_dir / "payments.csv"
            src.write_text("payment_id,amount,currency\nP1,1000.00,INR\n", encoding="utf-8")
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}

            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "init", "--case-dir", str(case_dir), "--case-id", "c-sync-1",
                    "--title", "Acme Sync", "--concern", "Process gap", "--period", "2026-03",
                    "--business", "Services", "--objective", "Check controls",
                    "--authorized-root", str(ev_dir), "--allow-non-private-dir",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "add-evidence", "--case-dir", str(case_dir), "--file", str(src),
                    "--source-owner", "bank", "--period", "2026-03", "--independence", "independent_financial",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            p_sync = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "state-sync", "--case-dir", str(case_dir), "--store-dir", str(store_dir),
                    "--company-id", "ACME-IN", "--currency", "INR",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            sync_out = json.loads(p_sync.stdout)
            self.assertEqual(sync_out["status"], "synced")
            self.assertEqual(sync_out["sources_synced"], 1)

            p_ctx = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "control-context", "--store-dir", str(store_dir), "--company-id", "ACME-IN",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            ctx = json.loads(p_ctx.stdout)
            self.assertEqual(ctx["company"]["company_id"], "ACME-IN")
            self.assertEqual(ctx["recent_cases"][0]["case_id"], "c-sync-1")

    def test_auto_sqlite_continuity_across_case_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            case_dir = root / "case_auto"
            store_dir = root / "store"
            ev_dir = root / "ev"
            ev_dir.mkdir()
            src = ev_dir / "payments.csv"
            src.write_text(
                "payment_id,vendor,amount,currency\nP1,V-1,1000.00,INR\n",
                encoding="utf-8",
            )
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}

            p_init = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "init", "--case-dir", str(case_dir), "--case-id", "c-auto-1",
                    "--title", "Auto Continuity", "--concern", "Duplicate check",
                    "--period", "2026-04", "--business", "Acme Co",
                    "--objective", "Verify cash outflows",
                    "--authorized-root", str(ev_dir), "--allow-non-private-dir",
                    "--store-dir", str(store_dir), "--company-id", "acme-auto",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            init_out = json.loads(p_init.stdout)
            self.assertEqual(init_out["company_id"], "acme-auto")
            self.assertEqual(Path(init_out["store_dir"]), store_dir)

            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "add-evidence", "--case-dir", str(case_dir), "--file", str(src),
                    "--source-owner", "ERP", "--period", "2026-04",
                    "--independence", "internal_accounting",
                ],
                capture_output=True, text=True, env=env, check=True,
            )

            store = FinDetStateStore(store_dir)
            ctx_after_ev = store.load_control_context("acme-auto")
            self.assertEqual(ctx_after_ev["recent_cases"][0]["case_id"], "c-auto-1")
            self.assertEqual(ctx_after_ev["stale_sources"], [])

            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "upsert-finding", "--case-dir", str(case_dir),
                    "--id", "FND-001", "--rank", "1", "--title", "Duplicate payout",
                    "--status", "verified_discrepancy", "--confidence", "high",
                    "--impact", "1000.00", "--currency", "INR",
                    "--summary", "Confirmed duplicate vendor disbursement in April.",
                    "--citations-json", json.dumps([{"file": str(src), "row": 2, "field": "payment_id", "value": "P1"}]),
                    "--calculations-json", json.dumps(["1000.00 * 1 = 1000.00"]),
                    "--alternatives-json", json.dumps(["Same-day bank reversal or duplicate ERP upload."]),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            ctx_after_fnd = store.load_control_context("acme-auto")
            self.assertEqual(len(ctx_after_fnd["open_issues_continuity"]), 1)
            self.assertEqual(len(ctx_after_fnd["open_decisions"]), 1)

            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "feedback", "--case-dir", str(case_dir), "--finding-id", "FND-001",
                    "--outcome", "dismissed",
                    "--explanation", "Reversed on bank statement same value date.",
                    "--verification-basis", "Bank statement credit reversal confirmed.",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            ctx_after_fb = store.load_control_context("acme-auto")
            self.assertEqual(ctx_after_fb["open_issues_continuity"], [])
            self.assertEqual(ctx_after_fb["open_decisions"], [])

            src.write_text(
                "payment_id,vendor,amount,currency\nP1,V-1,1000.00,INR\nP2,V-1,500.00,INR\n",
                encoding="utf-8",
            )
            p_res = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "resume", "--case-dir", str(case_dir), "--json",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            res_out = json.loads(p_res.stdout)
            self.assertIn("continuity_summary", res_out)
            stale = res_out["continuity_summary"]["stale_sources"]
            self.assertEqual(len(stale), 1)
            self.assertEqual(stale[0]["freshness_status"], "stale_modified_since_intake")

            # Cross-case continuity: a second case for the same company sees prior case history
            case_dir_2 = root / "case_auto_2"
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "init", "--case-dir", str(case_dir_2), "--case-id", "c-auto-2",
                    "--title", "May Follow-up", "--concern", "Follow-up",
                    "--period", "2026-05", "--business", "Acme Co",
                    "--objective", "Check May controls",
                    "--authorized-root", str(ev_dir), "--allow-non-private-dir",
                    "--store-dir", str(store_dir), "--company-id", "acme-auto",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            p_res_2 = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "resume", "--case-dir", str(case_dir_2), "--json",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            res_out_2 = json.loads(p_res_2.stdout)
            case_ids = {c["case_id"] for c in res_out_2["continuity_summary"]["recent_cases"]}
            self.assertEqual(case_ids, {"c-auto-1", "c-auto-2"})
            self.assertEqual(len(res_out_2["continuity_summary"]["stale_sources"]), 1)

    def test_verify_checks_sqlite_cache_hit_and_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            case_dir = root / "case_cache"
            store_dir = root / "store"
            ev_dir = root / "ev"
            ev_dir.mkdir()
            txns = ev_dir / "txns.csv"
            txns.write_text(
                "payment_id,vendor,date,amount,currency\n"
                "P1,Vendor A,2026-04-01,500.00,INR\n"
                "P2,Vendor A,2026-04-01,500.00,INR\n",
                encoding="utf-8",
            )
            out_file = case_dir / "working" / "dup.json"
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}

            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "init", "--case-dir", str(case_dir), "--case-id", "c-cache-1",
                    "--title", "Cache Test", "--concern", "Duplicates",
                    "--period", "2026-04", "--business", "Acme Co",
                    "--objective", "Cache check",
                    "--authorized-root", str(ev_dir), "--allow-non-private-dir",
                    "--store-dir", str(store_dir), "--company-id", "acme-cache",
                ],
                capture_output=True, text=True, env=env, check=True,
            )

            base_cmd = [
                sys.executable, "-B", str(SCRIPTS_DIR / "verify_checks.py"),
                "duplicates", "--input", str(txns),
                "--case-dir", str(case_dir), "--out", str(out_file),
                "--allow-non-private-dir",
            ]
            run1 = subprocess.run(base_cmd, capture_output=True, text=True, env=env, check=True)
            out1 = json.loads(run1.stdout)
            self.assertNotIn("cache_hit", out1)
            self.assertTrue(out_file.is_file())
            self.assertNotIn("cache_hit", json.loads(out_file.read_text(encoding="utf-8")))

            run2 = subprocess.run(base_cmd, capture_output=True, text=True, env=env, check=True)
            out2 = json.loads(run2.stdout)
            self.assertTrue(out2.get("cache_hit"))
            self.assertNotIn("cache_hit", json.loads(out_file.read_text(encoding="utf-8")))

            run_forced = subprocess.run(
                [*base_cmd, "--force-rerun"],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertNotIn("cache_hit", json.loads(run_forced.stdout))

            run_param_change = subprocess.run(
                [*base_cmd, "--date-window", "3"],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertNotIn("cache_hit", json.loads(run_param_change.stdout))

            txns.write_text(
                "payment_id,vendor,date,amount,currency\n"
                "P1,Vendor A,2026-04-01,500.00,INR\n"
                "P2,Vendor A,2026-04-01,500.00,INR\n"
                "P3,Vendor B,2026-04-02,900.00,INR\n",
                encoding="utf-8",
            )
            run_file_change = subprocess.run(base_cmd, capture_output=True, text=True, env=env, check=True)
            self.assertNotIn("cache_hit", json.loads(run_file_change.stdout))

            # Without --store-dir or --case-dir, behavior stays untouched and creates no SQLite file
            plain_out = root / "plain_dup.json"
            run_plain = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "verify_checks.py"),
                    "duplicates", "--input", str(txns),
                    "--out", str(plain_out), "--allow-non-private-dir",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertNotIn("cache_hit", json.loads(run_plain.stdout))


if __name__ == "__main__":
    unittest.main()
