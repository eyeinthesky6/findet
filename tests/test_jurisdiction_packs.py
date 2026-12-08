"""Isolated unit tests for composable IN/UK/UAE/US jurisdiction packs (Issue #28)."""

from __future__ import annotations

import csv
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

from checks.uae_statutory import check_uae_statutory_audit, is_valid_uae_trn  # noqa: E402
from checks.uk_statutory import check_uk_statutory_audit, is_valid_uk_vat  # noqa: E402
from checks.us_statutory import check_us_statutory_audit, is_valid_us_ein  # noqa: E402
from jurisdictions import resolve_active_jurisdictions  # noqa: E402
from triage import _build_title  # noqa: E402


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        w.writerows(rows)
    return path


class TestJurisdictionIsolationAndPacks(unittest.TestCase):
    def test_currency_alone_never_activates_foreign_jurisdiction(self) -> None:
        # A USD invoice for an Indian entity must NOT activate US statutory checks.
        res = resolve_active_jurisdictions(
            profile={"jurisdictions": ["IN"]},
            records=[{"invoice_id": "INV-1", "currency": "USD", "amount": "1200.00"}],
        )
        self.assertEqual(res["active_jurisdictions"], ["IN"])
        self.assertNotIn("US", res["plan"])

    def test_multi_geography_proof_and_isolation(self) -> None:
        res = resolve_active_jurisdictions(
            records=[
                {"entity": "India Co", "gstin": "29AABCU9603R1ZM"},
                {"entity": "UK Co", "vat_number": "GB999999973"},
                {"entity": "UAE Co", "trn": "100123456789012"},
                {"entity": "US Co", "ein": "12-3456789"},
            ]
        )
        self.assertEqual(res["active_jurisdictions"], ["IN", "UK", "AE", "US"])
        self.assertFalse(res["universal_only"])

    def test_uk_standalone_checks_and_titles(self) -> None:
        self.assertTrue(is_valid_uk_vat("GB999999973"))
        self.assertFalse(is_valid_uk_vat("GB123456789"))
        res = check_uk_statutory_audit(
            vat_books=[
                {
                    "file": "vat.csv", "row": 2, "invoice_id": "UK-1", "period": "2026-Q1",
                    "side": "output", "vat_number": "GB123456789", "net_amount": "1000.00",
                    "vat_amount": "150.00", "currency": "GBP",
                },
            ],
            vat_return=[
                {"file": "ret.csv", "row": 2, "period": "2026-Q1", "box1_output_vat": "200.00", "currency": "GBP"},
            ],
            payroll_register=[
                {"file": "pay.csv", "row": 2, "period": "2026-03", "paye_tax": "500.00", "employee_nic": "100.00", "employer_nic": "150.00", "currency": "GBP"},
            ],
            rti_remittances=[
                {"file": "rti.csv", "row": 2, "period": "2026-03", "remitted_amount": "600.00", "currency": "GBP"},
            ],
            dormant_entities=[
                {"file": "dorm.csv", "row": 2, "entity": "Dormant UK Ltd", "company_status": "dormant", "movement_amount": "250.00", "purpose": "consulting", "currency": "GBP"},
            ],
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertEqual(kinds, {
            "uk_invalid_vat_number",
            "uk_vat_rate_anomaly",
            "uk_vat_return_mismatch",
            "uk_paye_rti_mismatch",
            "uk_dormant_account_activity",
        })
        for f in res["findings"]:
            self.assertNotIn(f["kind"], _build_title(f, f["id"]))

    def test_uae_standalone_checks_and_free_zone_guard(self) -> None:
        self.assertTrue(is_valid_uae_trn("100123456789012"))
        self.assertFalse(is_valid_uae_trn("200123456789012"))
        res = check_uae_statutory_audit(
            vat_books=[
                {
                    "file": "uae_vat.csv", "row": 2, "invoice_id": "AE-1", "period": "2026-Q1",
                    "side": "output", "trn": "200123456789012", "net_amount": "1000.00",
                    "vat_amount": "120.00", "currency": "AED",
                },
            ],
            vat_return=[
                {"file": "uae_ret.csv", "row": 2, "period": "2026-Q1", "output_vat": "50.00", "currency": "AED"},
            ],
            tax_summary=[
                {"file": "ct.csv", "row": 2, "entity": "Mainland Co", "regime": "mainland", "taxable_income": "575000.00", "ct_provision": "0.00", "currency": "AED"},
                {"file": "ct.csv", "row": 3, "entity": "QFZP Co", "regime": "qualifying_free_zone", "taxable_income": "900000.00", "ct_provision": "0.00", "currency": "AED"},
                {"file": "ct.csv", "row": 4, "entity": "Unknown Co", "regime": "", "taxable_income": "500000.00", "ct_provision": "0.00", "currency": "AED"},
            ],
            payroll_register=[
                {"file": "pay.csv", "row": 2, "period": "2026-03", "net_pay": "40000.00", "currency": "AED"},
            ],
            wps_transfers=[
                {"file": "wps.csv", "row": 2, "period": "2026-03", "paid_amount": "35000.00", "currency": "AED"},
            ],
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertEqual(kinds, {
            "uae_invalid_trn",
            "uae_vat_rate_anomaly",
            "uae_vat_return_mismatch",
            "uae_corporate_tax_provision_gap",
            "uae_corporate_tax_scope_unknown",
            "uae_wps_salary_mismatch",
        })
        # QFZP Co must NOT be flagged for 9% mainland CT provision gap
        ct_entities = {f.get("entity") for f in res["findings"] if f["kind"] == "uae_corporate_tax_provision_gap"}
        self.assertEqual(ct_entities, {"Mainland Co"})

    def test_us_standalone_checks_and_corp_lookalike_guard(self) -> None:
        self.assertTrue(is_valid_us_ein("12-3456789"))
        self.assertFalse(is_valid_us_ein("07-3456789"))
        res = check_us_statutory_audit(
            vendors=[
                {"file": "v.csv", "row": 2, "vendor_id": "V1", "vendor_name": "Solo LLC", "ein": "07-1234567", "entity_type": "LLC", "w9_on_file": "", "currency": "USD"},
                {"file": "v.csv", "row": 3, "vendor_id": "V2", "vendor_name": "Cloud Corp", "ein": "12-3456789", "entity_type": "C-Corp", "w9_on_file": "", "currency": "USD"},
            ],
            vendor_payments=[
                {"file": "vp.csv", "row": 2, "vendor_id": "V1", "vendor_name": "Solo LLC", "paid_amount": "1200.00", "currency": "USD"},
                {"file": "vp.csv", "row": 3, "vendor_id": "V2", "vendor_name": "Cloud Corp", "paid_amount": "5000.00", "currency": "USD"},
            ],
            sales_tax_books=[
                {"file": "st.csv", "row": 2, "state": "CA", "sales_tax_collected": "825.00", "currency": "USD"},
            ],
            sales_tax_returns=[
                {"file": "str.csv", "row": 2, "state": "CA", "tax_reported": "700.00", "currency": "USD"},
            ],
            payroll_register=[
                {"file": "pr.csv", "row": 2, "period": "2026-Q1", "federal_tax": "1000.00", "employee_fica": "500.00", "employer_fica": "500.00", "currency": "USD"},
            ],
            form_941_payments=[
                {"file": "941.csv", "row": 2, "period": "2026-Q1", "paid_amount": "1800.00", "currency": "USD"},
            ],
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertEqual(kinds, {
            "us_invalid_ein",
            "us_1099_threshold_exception",
            "us_sales_tax_mismatch",
            "us_payroll_941_mismatch",
        })
        # Cloud Corp (C-Corp) must be excluded from 1099-NEC exception
        flagged_1099 = [f["vendor_name"] for f in res["findings"] if f["kind"] == "us_1099_threshold_exception"]
        self.assertEqual(flagged_1099, ["Solo LLC"])

    def test_cli_profile_and_jurisdiction_plan_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            prof_dir = root / "profile"
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}

            p1 = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "profile_manager.py"),
                    "init", "--profile-dir", str(prof_dir),
                    "--company", "Global Ops", "--currency", "USD",
                    "--jurisdictions", "IN,UK", "--allow-non-private-dir",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            init_out = json.loads(p1.stdout)
            self.assertEqual(init_out["jurisdictions"], ["IN", "UK"])

            entities_json = json.dumps([
                {"entity_id": "E1", "name": "Global US Inc", "jurisdiction": "US", "currency": "USD"},
                {"entity_id": "E2", "name": "Global UAE LLC", "jurisdiction": "UAE", "currency": "AED", "regime": "mainland"},
            ])
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "profile_manager.py"),
                    "set-jurisdictions", "--profile-dir", str(prof_dir),
                    "--jurisdictions", "IN,UK", "--entities-json", entities_json,
                ],
                capture_output=True, text=True, env=env, check=True,
            )

            p2 = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "verify_checks.py"),
                    "jurisdiction-plan", "--profile-dir", str(prof_dir),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            plan = json.loads(p2.stdout)
            self.assertEqual(plan["active_jurisdictions"], ["IN", "UK", "US", "AE"])

            # Verify standalone CLI execution of uk-audit
            vat_csv = _write_csv(root / "uk_vat.csv", ["invoice_id", "period", "side", "vat_number", "net_amount", "vat_amount", "currency"], [
                ["UK-10", "2026-Q1", "output", "GB123456789", "1000.00", "200.00", "GBP"],
            ])
            p3 = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "verify_checks.py"),
                    "uk-audit", "--vat-books", str(vat_csv), "--default-currency", "GBP",
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            uk_out = json.loads(p3.stdout)
            self.assertEqual(uk_out["check"], "uk_audit")
            self.assertEqual(uk_out["findings"][0]["kind"], "uk_invalid_vat_number")


if __name__ == "__main__":
    unittest.main()
