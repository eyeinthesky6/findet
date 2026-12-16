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
from export_excel import write_multi_sheet_xlsx  # noqa: E402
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

    def test_approval_bypass_requires_applicable_policy_and_complete_evidence(self) -> None:
        payment = {"payment_id": "P-1", "amount": "1000", "date": "2026-03-10", "currency": "INR"}
        other_approval = {"payment_id": "P-2", "currency": "INR"}
        late_approval = {"payment_id": "P-1", "approved_date": "2026-03-11", "currency": "INR"}
        policy = {
            "payment_id": "P-1", "policy_status": "pre_payment_required", "approval_records_complete": "true",
            "_source_file": "approval-evidence.csv", "_source_row": 2, "currency": "INR",
        }
        for approvals in ([], [other_approval], [late_approval]):
            for evidence in (None, [{**policy, "approval_records_complete": "false"}]):
                with self.subTest(approvals=approvals, evidence=evidence):
                    finding = check_process_gaps(payments=[payment], approvals=approvals, approval_evidence=evidence)["findings"][0]
                    self.assertNotIn(finding["gap_type"], {"policy_not_followed", "control_never_existed"})
                    self.assertNotEqual(finding["status"], "verified_discrepancy")
                    self.assertIsNone(finding["excess_amount"])
            verified = check_process_gaps(payments=[payment], approvals=approvals, approval_evidence=[policy])["findings"][0]
            self.assertEqual(verified["gap_type"], "policy_not_followed")
            self.assertEqual(verified["status"], "verified_discrepancy")
            self.assertEqual(verified["citations"][-1]["file"], "approval-evidence.csv")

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
            receipts=[{"file": "grn.csv", "row": 2, "invoice_id": "INV-1", "grn_id": "GRN-1", "currency": "INR"}],
            approvals=[{"file": "appr.csv", "row": 2, "invoice_id": "INV-1", "approved_by": "alice@co.in", "approved_date": "2026-03-09", "currency": "INR"}],
            compensating_controls=[{"process_name": "purchase_to_pay", "verified": "true", "control_description": "Founder reviews bank statement weekly"}],
        )
        self.assertEqual(comp_res["findings"], [])
        self.assertEqual(comp_res["lookalikes_filtered"][0]["kind"], "compensating_control_recorded")
        # A bank review can compensate for the shared role but cannot prove delivery.
        incomplete = check_process_gaps(
            payments=[{"payment_id": "P1", "invoice_ref": "INV-1", "amount": "50", "released_by": "A", "currency": "INR"}],
            receipts=[{"invoice_id": "INV-1", "currency": "INR"}],
            approvals=[{"invoice_id": "INV-1", "approved_by": "A", "currency": "INR"}],
            compensating_controls=[{"process_name": "purchase_to_pay", "verified": "true",
                                    "control_description": "Founder reviews bank statement weekly"}],
        )
        self.assertEqual([f["kind"] for f in incomplete["findings"]], ["process_gap_missing_independent_receipt"])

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
                self.assertEqual(store.schema_version(), 11)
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

    def test_portability_unfamiliar_filenames_and_sqlite_learned_mappings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            store_dir = root / "store"
            ev_dir = root / "ev"
            ev_dir.mkdir()
            # Meaningless filename & non-standard column headers (plus misleading column name)
            f1 = ev_dir / "export_231.csv"
            f1.write_text(
                "Journal_Slot,Settlement_Dt,Counterparty_Ref,Internal_Memo,Transacted_Val\n"
                "JS-901,2026-05-01,Northstar Labs,Ref 123,12500.00\n"
                "JS-902,2026-05-02,Northstar Labs,Ref 123,12500.00\n",
                encoding="utf-8",
            )
            f2 = ev_dir / "export_232.csv"
            f2.write_text(
                "Journal_Slot,Settlement_Dt,Counterparty_Ref,Internal_Memo,Transacted_Val\n"
                "JS-903,2026-06-01,Northstar Labs,Ref 999,8400.00\n",
                encoding="utf-8",
            )
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}

            p_insp1 = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "map_table.py"), "inspect", "--input", str(f1)],
                capture_output=True, text=True, env=env, check=True,
            )
            insp1 = json.loads(p_insp1.stdout)
            self.assertEqual(insp1["mapping_confidence"], "unconfirmed_hint")
            self.assertTrue(insp1["requires_confirmation"])
            self.assertEqual(insp1["saved_company_mappings"], [])

            mapped1 = root / "mapped1.csv"
            cols = {
                "payment_id": "Journal_Slot",
                "date": "Settlement_Dt",
                "vendor_name": "Counterparty_Ref",
                "amount": "Transacted_Val",
            }
            p_map1 = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "map_table.py"),
                    "map", "--input", str(f1), "--out", str(mapped1),
                    "--columns-json", json.dumps(cols),
                    "--date-col", "date", "--default-currency", "GBP",
                    "--store-dir", str(store_dir), "--company-id", "acme-uk",
                    "--save-mapping-key", "ap_custom_v1", "--allow-non-private-dir",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertEqual(json.loads(p_map1.stdout)["saved_mapping_key"], "ap_custom_v1")

            # Subsequent unfamiliar file matches company's SQLite semantic mapping automatically
            p_insp2 = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "map_table.py"),
                    "inspect", "--input", str(f2),
                    "--store-dir", str(store_dir), "--company-id", "acme-uk",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            insp2 = json.loads(p_insp2.stdout)
            self.assertEqual(len(insp2["saved_company_mappings"]), 1)
            self.assertEqual(insp2["saved_company_mappings"][0]["scope_key"], "ap_custom_v1")

            mapped2 = root / "mapped2.csv"
            p_map2 = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "map_table.py"),
                    "map", "--input", str(f2), "--out", str(mapped2),
                    "--preset", "ap_custom_v1",
                    "--store-dir", str(store_dir), "--company-id", "acme-uk",
                    "--allow-non-private-dir",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertEqual(json.loads(p_map2.stdout)["rows_written"], 1)

    def test_portability_forensics_and_cfo_brief_with_custom_coa_and_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            store_dir = root / "store"
            journals = root / "dump_88.csv"
            journals.write_text(
                "journal_id,posting_date,account,debit,credit,currency,entered_by,approved_by\n"
                "JE-1,2026-05-10,Barclays Treasury Operating,0,25000.00,GBP,u1,u2\n"
                "JE-2,2026-05-10,Subcontractor Clearing,25000.00,0,GBP,u1,u2\n",
                encoding="utf-8",
            )
            pnl_csv = root / "dump_89.csv"
            pnl_csv.write_text(
                "Ledger_Head,Net_Value,Currency\n"
                "Retainer Billings,200000.00,GBP\n"
                "Subcontractor Clearing,80000.00,GBP\n"
                "Studio Rent,20000.00,GBP\n",
                encoding="utf-8",
            )
            arap_csv = root / "dump_90.csv"
            arap_csv.write_text(
                "Bucket,Open_Val,Overdue_Days,Currency\n"
                "Customer Balance,50000.00,15,GBP\n"
                "Trade Creditors,30000.00,5,GBP\n",
                encoding="utf-8",
            )
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}

            coa_map = {
                "Barclays Treasury Operating": "cash_bank",
                "Retainer Billings": "revenue",
                "Subcontractor Clearing": "cogs",
                "Studio Rent": "opex",
            }
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "state_store.py"),
                    "save-mapping", "--store-dir", str(store_dir),
                    "--company-id", "acme-uk", "--currency", "GBP",
                    "--kind", "coa_role", "--scope-key", "default_coa",
                    "--mapping-json", json.dumps(coa_map),
                ],
                capture_output=True, text=True, env=env, check=True,
            )

            # Without regex hacks for Barclays, SQLite learned COA role triggers negative cash lead
            frd_out = root / "frd.json"
            p_frd = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "verify_checks.py"),
                    "forensics", "--journals", str(journals),
                    "--store-dir", str(store_dir), "--company-id", "acme-uk",
                    "--default-currency", "GBP", "--out", str(frd_out), "--allow-non-private-dir",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            frd_res = json.loads(p_frd.stdout)
            subtypes = [f.get("subtype") for f in frd_res.get("findings", [])]
            self.assertIn("negative_cash_or_bank_balance", subtypes)

            # Long-form P&L + custom AR/AP columns + custom side labels consume SQLite COA roles
            p_cfo = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "cfo_brief.py"),
                    "--company-id", "acme-uk", "--entity", "Acme UK Ltd",
                    "--period", "2026-05", "--currency", "GBP",
                    "--pnl", str(pnl_csv), "--ar-ap", str(arap_csv),
                    "--store-dir", str(store_dir),
                    "--columns-json", json.dumps({
                        "account": "Ledger_Head",
                        "amount": "Net_Value",
                        "ledger_side": "Bucket",
                        "open_amount": "Open_Val",
                        "days_overdue": "Overdue_Days",
                    }),
                    "--side-map", json.dumps({"Customer Balance": "AR", "Trade Creditors": "AP"}),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            cfo_res = json.loads(p_cfo.stdout)
            kpis = cfo_res["kpis"]
            self.assertEqual(kpis["currency"], "GBP")
            self.assertEqual(kpis["revenue"], "200000.00")
            self.assertEqual(kpis["gross_profit"], "120000.00")
            self.assertEqual(kpis["gross_margin_pct"], "60.00")
            self.assertEqual(kpis["operating_profit"], "100000.00")
            self.assertEqual(kpis["ar_total"], "50000.00")
            self.assertEqual(kpis["ar_overdue"], "50000.00")
            self.assertEqual(kpis["ap_total"], "30000.00")
            self.assertEqual(kpis["ap_overdue"], "30000.00")

    def test_completeness_respects_sqlite_coa_roles_for_custom_categories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            store_dir = root / "store"
            invoices = root / "inv.csv"
            invoices.write_text(
                "invoice_no,po_id,vendor_name,date,category,amount,currency\n"
                "INV-1,PO-1,Cloud Co,2026-05-01,Cloud Infrastructure,40000.00,INR\n"
                "INV-2,,SaaS Co,2026-05-02,Retainer Subscription,6000.00,INR\n"
                "INV-3,,SaaS Co,2026-05-03,Retainer Subscription,6000.00,INR\n"
                "INV-4,PO-2,Hardware Co,2026-05-04,goods,20000.00,INR\n",
                encoding="utf-8",
            )
            grns = root / "grns.csv"
            grns.write_text(
                "grn_id,po_id,vendor_name,date,amount,currency\n"
                "GRN-0,PO-0,Other Co,2026-05-01,1000.00,INR\n",
                encoding="utf-8",
            )
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}
            cat_roles = {
                "Cloud Infrastructure": "non_goods",
                "Retainer Subscription": "non_ap_split",
            }
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "state_store.py"),
                    "save-mapping", "--store-dir", str(store_dir),
                    "--company-id", "acme-cmp", "--currency", "INR",
                    "--kind", "coa_role", "--scope-key", "custom_categories",
                    "--mapping-json", json.dumps(cat_roles),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            out_file = root / "cmp.json"
            p_cmp = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "verify_checks.py"),
                    "completeness", "--invoices", str(invoices),
                    "--goods-receipts", str(grns),
                    "--approval-threshold", "10000",
                    "--store-dir", str(store_dir), "--company-id", "acme-cmp",
                    "--out", str(out_file), "--allow-non-private-dir",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            res = json.loads(p_cmp.stdout)
            findings = res.get("findings", [])
            po_ids = [f.get("po_id") for f in findings]
            self.assertEqual(po_ids, ["PO-2"])
            self.assertEqual(findings[0]["kind"], "missing_independent_delivery_proof")

    def test_portability_multitab_xlsx_misleading_columns_and_just_help_me(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            store_dir = root / "store"
            ev_dir = root / "ev"
            ev_dir.mkdir()
            xlsx_path = ev_dir / "export_231.xlsx"
            orig_ws = os.environ.get("FINDET_WORKSPACE")
            os.environ["FINDET_WORKSPACE"] = str(root)
            try:
                write_multi_sheet_xlsx(
                    xlsx_path,
                    [
                        (
                            "Tab_B",
                            [
                                ["Ticket_ID", "Ref_Code", "Settlement_Dt", "Counterparty", "Net_Value"],
                                ["TX-1", "9981", "15/05/2026", "NS Labs", "₹1,25,000"],
                                ["TX-2", "9982", "16/05/2026", "NS Labs", "₹25,000"],
                                ["Grand Total", "", "", "", "₹1,50,000"],
                            ],
                        ),
                        (
                            "Tab_A",
                            [
                                ["Stream_Label", "Period_End", "Gross_Billings", "Cur"],
                                ["SaaS Billings", "2026-05-31", "180000.00", "INR"],
                                ["Advisory Retainers", "2026-05-31", "70000.00", "INR"],
                                ["Delivery Cost", "2026-05-31", "90000.00", "INR"],
                            ],
                        ),
                    ],
                )
            finally:
                if orig_ws is None:
                    os.environ.pop("FINDET_WORKSPACE", None)
                else:
                    os.environ["FINDET_WORKSPACE"] = orig_ws

            env = {**os.environ, "FINDET_WORKSPACE": str(root)}
            orig_bytes = xlsx_path.read_bytes()

            # 1. Inspect unfamiliar workbook via discover & map_table without guessing
            p_disc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "discover.py"), "inspect", "--input", str(xlsx_path)],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertEqual(json.loads(p_disc.stdout)["files_count"], 1)

            p_insp = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "map_table.py"), "inspect", "--input", str(xlsx_path), "--sheet", "Tab_B"],
                capture_output=True, text=True, env=env, check=True,
            )
            insp = json.loads(p_insp.stdout)
            self.assertEqual(insp["sheets"], ["Tab_B", "Tab_A"])
            self.assertEqual(insp["mapping_confidence"], "unconfirmed_hint")
            self.assertNotIn("Ref_Code", insp["suggested_column_map"].values())

            # 2. Agent specifies columns to normalize Tab_B into working/
            p_norm = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "discover.py"), "normalize",
                    "--input", str(xlsx_path), "--workspace-dir", str(store_dir),
                    "--company-id", "acme-xlsx", "--money-cols", "Net_Value",
                    "--date-cols", "Settlement_Dt", "--drop-footer-labels", "Grand Total",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            norm_res = json.loads(p_norm.stdout)
            self.assertEqual(norm_res["footers_dropped"], 1)
            self.assertEqual(norm_res["money_cells_fixed"], 2)
            self.assertEqual(norm_res["dates_fixed"], 2)
            self.assertEqual(xlsx_path.read_bytes(), orig_bytes)

            # 3. Map Tab_A (multiple revenue streams) and evaluate via SQLite COA roles in cfo_brief.py
            mapped_pnl = root / "mapped_tab_a.csv"
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "map_table.py"),
                    "map", "--input", str(xlsx_path), "--sheet", "Tab_A",
                    "--out", str(mapped_pnl),
                    "--columns-json", json.dumps({"account": "Stream_Label", "amount": "Gross_Billings", "currency": "Cur"}),
                    "--allow-non-private-dir",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "state_store.py"),
                    "save-mapping", "--store-dir", str(store_dir),
                    "--company-id", "acme-xlsx", "--currency", "INR",
                    "--kind", "coa_role", "--scope-key", "stream_coa",
                    "--mapping-json", json.dumps({
                        "SaaS Billings": "revenue",
                        "Advisory Retainers": "revenue",
                        "Delivery Cost": "cogs",
                    }),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            p_cfo = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "cfo_brief.py"),
                    "--company-id", "acme-xlsx", "--entity", "Acme XLSX",
                    "--period", "2026-05", "--currency", "INR",
                    "--pnl", str(mapped_pnl), "--store-dir", str(store_dir),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            kpis = json.loads(p_cfo.stdout)["kpis"]
            self.assertEqual(kpis["revenue"], "250000.00")
            self.assertEqual(kpis["gross_profit"], "160000.00")
            self.assertEqual(kpis["gross_margin_pct"], "64.00")

    def test_goals_cli_and_one_decision_inbox_progressive_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            case_dir = root / "case_inbox"
            store_dir = root / "store"
            ev_dir = root / "ev"
            ev_dir.mkdir()
            src = ev_dir / "bank.csv"
            src.write_text("payment_id,amount,currency\nP1,15000.00,INR\n", encoding="utf-8")
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}

            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "init", "--case-dir", str(case_dir), "--case-id", "c-inb-1",
                    "--title", "Inbox Test", "--concern", "Controls & runway",
                    "--period", "2026-06", "--business", "Acme Co",
                    "--objective", "Prioritize actions",
                    "--authorized-root", str(ev_dir), "--allow-non-private-dir",
                    "--store-dir", str(store_dir), "--company-id", "acme-inb",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "add-evidence", "--case-dir", str(case_dir), "--file", str(src),
                    "--source-owner", "bank", "--period", "2026-06", "--independence", "independent_financial",
                ],
                capture_output=True, text=True, env=env, check=True,
            )

            # Set two goals via case_manager CLI (one active, one achieved)
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "set-goal", "--case-dir", str(case_dir), "--goal-id", "G-RUNWAY",
                    "--title", "Protect 13-week cash runway", "--category", "runway",
                    "--target-value", "2500000", "--priority", "1",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "set-goal", "--case-dir", str(case_dir), "--goal-id", "G-CTRL",
                    "--title", "Tighten payout controls", "--category", "controls",
                    "--status", "active", "--priority", "2",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"),
                    "set-goal", "--case-dir", str(case_dir), "--goal-id", "G-OLD",
                    "--title", "Old margin goal", "--category", "profitability",
                    "--status", "achieved", "--priority", "3",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            p_goals_active = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"), "goals", "--case-dir", str(case_dir)],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertEqual([g["goal_id"] for g in json.loads(p_goals_active.stdout)["goals"]], ["G-RUNWAY", "G-CTRL"])
            p_goals_all = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"), "goals", "--case-dir", str(case_dir), "--include-inactive"],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertEqual(len(json.loads(p_goals_all.stdout)["goals"]), 3)

            # Seed items across all 4 inbox states in FinDetStateStore
            store = FinDetStateStore(store_dir)
            store.upsert_decision(
                company_id="acme-inb", decision_id="DEC-HIGH", case_id="c-inb-1",
                title="Stop unapproved payout", impact_amount="150000.00", currency="INR",
                confidence_tier="verified", recommended_action="Hold transfer and obtain CFO sign-off.",
                authority_level="execute_with_approval", citations=[{"file": "bank.csv", "row": 2}],
            )
            store.upsert_decision(
                company_id="acme-inb", decision_id="DEC-PREP", case_id="c-inb-1",
                title="Prepare weekly collection draft", impact_amount="45000.00", currency="INR",
                confidence_tier="derived", recommended_action="Draft polite payment reminder for customer.",
                authority_level="prepare",
            )
            store.upsert_control_gap(
                company_id="acme-inb", gap_id="GAP-SOD", case_id="c-inb-1",
                process_name="vendor_payouts", gap_type="control_never_existed",
                applicable_control="Require second approver above threshold.",
            )
            store.upsert_information_need(
                company_id="acme-inb", need_id="NEED-PAY", case_id="c-inb-1",
                question="Confirm November payroll total",
                why_it_matters="Changes week-5 cash buffer warning.",
                smallest_input="November payroll register CSV", priority=1,
            )
            store.upsert_issue_continuity(
                company_id="acme-inb", issue_key="misc:OBS-1", case_id="c-inb-1",
                status="observed", summary="Small rounding variance under watch.",
            )
            # Mark source stale via modification + resume
            src.write_text("payment_id,amount,currency\nP1,15000.00,INR\nP2,100.00,INR\n", encoding="utf-8")
            p_res = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"), "resume", "--case-dir", str(case_dir), "--json"],
                capture_output=True, text=True, env=env, check=True,
            )
            res_out = json.loads(p_res.stdout)
            self.assertIn("inbox_summary", res_out)
            self.assertEqual(res_out["inbox_summary"]["total_count"], 6)

            # Simple mode caps at 5 items, omits citations/authority_level, ranks needs_you first
            p_simple = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"), "inbox", "--case-dir", str(case_dir), "--mode", "simple"],
                capture_output=True, text=True, env=env, check=True,
            )
            simple_box = json.loads(p_simple.stdout)
            self.assertEqual(simple_box["total_count"], 6)
            self.assertEqual(simple_box["shown_count"], 5)
            self.assertEqual(simple_box["counts_by_state"], {
                "needs_you": 2,
                "waiting_for_info": 2,
                "findet_handling": 1,
                "monitoring": 1,
            })
            self.assertEqual(simple_box["items"][0]["inbox_id"], "DEC-HIGH")
            self.assertEqual(simple_box["items"][0]["state"], "needs_you")
            self.assertNotIn("citations", simple_box["items"][0])
            self.assertNotIn("authority_level", simple_box["items"][0])
            self.assertIn("Tighten payout controls", simple_box["items"][0]["goal_aligned"])

            # Advanced mode surfaces all 6 items with full provenance/authority metadata
            p_adv = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "case_manager.py"), "inbox", "--case-dir", str(case_dir), "--mode", "advanced"],
                capture_output=True, text=True, env=env, check=True,
            )
            adv_box = json.loads(p_adv.stdout)
            self.assertEqual(adv_box["shown_count"], 6)
            self.assertEqual(adv_box["items"][0]["authority_level"], "execute_with_approval")
            self.assertEqual(adv_box["items"][0]["citations"], [{"file": "bank.csv", "row": 2}])


if __name__ == "__main__":
    unittest.main()
