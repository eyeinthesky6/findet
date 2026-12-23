"""Isolated unit tests for composable IN/UK/UAE/US jurisdiction packs (Issue #28)."""

from __future__ import annotations

import csv
import json
import os
import re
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
from finmath import load_records  # noqa: E402
from jurisdictions import build_country_discovery_plan, build_us_discovery_plan, resolve_active_jurisdictions  # noqa: E402
from map_table import _suggest_column_mapping, _suggest_currency_hint  # noqa: E402
from triage import _build_title, _compute_detective_correlations, _infer_check_family  # noqa: E402


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        w.writerows(rows)
    return path


class TestJurisdictionIsolationAndPacks(unittest.TestCase):
    def test_us_discovery_keeps_working_when_requested_payroll_scope_is_unresolved(self) -> None:
        rows = [
            {"entity_id": "ACME", "period": "2026-Q1", "currency": "USD", "fit_withheld": 100, "file": "payroll.csv"},
            {"entity_id": "OTHER", "period": "2026-Q1", "currency": "USD", "eftps_amount": 100, "file": "subsidiary.csv"},
            {"entity_id": "ACME", "period": "2026-Q2", "currency": "USD", "eftps_amount": 100, "file": "later.csv"},
            {"entity_id": "ACME", "period": "2026-Q1", "currency": "CAD", "eftps_amount": 100, "file": "foreign.csv"},
            {"entity_id": "ACME", "period": "2026-Q1", "entity_country": "Canada", "eftps_amount": 100, "file": "canada.csv"},
            {"date": "2026-03-03", "amount": 10, "description": "Bank activity", "file": "bank.csv"},
        ]
        general = build_us_discovery_plan(rows)
        self.assertIsNone(general["critical_question"])
        self.assertEqual(general["next_check"]["focus"], "bank")

        payroll = build_us_discovery_plan(rows, focus="payroll")
        self.assertIsNone(payroll["next_check"])
        self.assertIn("employer and liability period", payroll["critical_question"])
        self.assertEqual(payroll["evidence_inventory"]["form_941_deposits"]["row_count"], 3)

        rows.append({"entity_id": "ACME", "period": "2026-Q1", "currency": "USD", "eftps_amount": 100, "file": "deposits.csv"})
        payroll = build_us_discovery_plan(rows, focus="payroll")
        self.assertEqual(payroll["next_check"]["routes"], [
            {"command": "us-audit", "input_flags": ["--payroll-register", "--form-941-payments"]},
        ])
        self.assertIsNone(payroll["critical_question"])

    def test_us_discovery_requires_populated_fields_and_distinguishes_tax_reports(self) -> None:
        plan = build_us_discovery_plan([
            {"Date": "2026-01-03", "Amount": "", "Description": "Unused row"},
            {"Date": "2026-01-04", "Amount": 0, "Description": "No charge", "file": "bank.csv"},
            {"State": "CA", "Tax Amount": "100.00", "file": "unidentified-tax.csv"},
            {"State": "CA", "Tax Collected": "100.00", "file": "sales.csv"},
            {"State": "NY", "Tax Reported": "100.00", "file": "return.csv"},
            {"Payment Date": "2026-01-15", "Tax Type": "Form 940", "EFTPS Amount": "100.00", "file": "futa.csv"},
        ])
        inventory = plan["evidence_inventory"]
        self.assertEqual(inventory["bank_activity"]["row_count"], 1)
        self.assertEqual(inventory["form_941_deposits"]["row_count"], 0)
        self.assertEqual(inventory["sales_tax_books"]["row_count"], 1)
        self.assertEqual(inventory["sales_tax_returns"]["row_count"], 1)
        sales_tax = next(item for item in plan["recommended_next_checks"] if item["focus"] == "sales-tax")
        self.assertEqual(sales_tax["blocker"], "scope_needed")

    def test_us_discovery_normalizes_common_csv_headers(self) -> None:
        plan = build_us_discovery_plan([
            {"Transaction Date": "2026-01-03", "Transaction Amount": "42.00", "Account Name": "Checking", "Memo": "Cloud Tools", "file": "bank.csv"},
            {"Invoice #": "INV-1", "Transaction Amount": "100.00", "file": "invoices.csv"},
            {"Account Name": "Checking", "Debit": "42.00", "Credit": "0.00", "file": "ledger.csv"},
        ])
        self.assertEqual(plan["evidence_inventory"]["bank_activity"]["row_count"], 1)
        self.assertEqual(plan["evidence_inventory"]["general_ledger"]["row_count"], 1)
        self.assertEqual(plan["evidence_inventory"]["invoices_or_bills"]["row_count"], 1)

    def test_us_discovery_recognizes_post_date_and_postdate_bank_exports(self) -> None:
        plan = build_us_discovery_plan([
            {"Post Date": "2026-01-03", "Amount": "42.00", "Merchant": "Cloud Tools", "file": "bank.csv"},
            {"PostDate": "2026-01-04", "Amount": "18.00", "Merchant": "Card Tools", "file": "card.csv"},
        ])
        self.assertEqual(plan["evidence_inventory"]["bank_activity"]["row_count"], 2)

    def test_us_discovery_recognizes_bill_number_and_bill_date_export(self) -> None:
        plan = build_us_discovery_plan([
            {"Bill Number": "BILL-1001", "Bill Date": "2026-01-10", "Amount": "250.00", "file": "bills.csv"},
        ])
        self.assertEqual(plan["evidence_inventory"]["invoices_or_bills"]["row_count"], 1)
        invoice_screen = next(
            item for item in plan["recommended_next_checks"]
            if item["check"] == "universal invoice and bill screen"
        )
        self.assertEqual(invoice_screen["status"], "ready")
        self.assertIsNone(plan["critical_question"])

    def test_us_discovery_recognizes_debit_amount_credit_amount_ledger_export(self) -> None:
        plan = build_us_discovery_plan([
            {"Account Name": "Checking", "Debit Amount": "42.00", "Credit Amount": "0.00", "file": "ledger.csv"},
        ])
        self.assertEqual(plan["evidence_inventory"]["general_ledger"]["row_count"], 1)

    def test_us_discovery_recognizes_form_941_tax_type_with_deposit_date(self) -> None:
        plan = build_us_discovery_plan([
            {"Deposit Date": "2026-01-15", "Tax Type": "Form 941", "Amount": "400.00", "file": "eftps.csv"},
        ])
        self.assertEqual(plan["evidence_inventory"]["form_941_deposits"]["row_count"], 1)

    def test_us_discovery_recognizes_identified_form_941_payment_date(self) -> None:
        plan = build_us_discovery_plan([
            {"Payment Date": "2026-01-15", "Tax Type": "Form 941", "Amount": "400.00", "file": "eftps.csv"},
        ])
        self.assertEqual(plan["evidence_inventory"]["form_941_deposits"]["row_count"], 1)

    def test_us_discovery_accepts_debit_amount_credit_amount_ledger_screen(self) -> None:
        plan = build_us_discovery_plan([
            {"Account Name": "Checking", "Debit Amount": "42.00", "Credit Amount": "0.00", "file": "combined.csv"},
        ])
        self.assertEqual(plan["evidence_inventory"]["general_ledger"]["row_count"], 1)
        ledger = next(item for item in plan["recommended_next_checks"] if item["check"] == "universal ledger screen")
        self.assertEqual(ledger["status"], "ready")

    def test_us_discovery_requests_independent_source_for_same_input_form_941(self) -> None:
        plan = build_us_discovery_plan([
            {"Pay Date": "2026-01-31", "Federal Income Tax": "400.00", "file": "combined.csv"},
            {"Deposit Date": "2026-02-15", "Tax Type": "Form 941", "Amount": "400.00", "file": "combined.csv"},
        ])
        self.assertEqual(plan["evidence_inventory"]["form_941_deposits"]["row_count"], 1)
        self.assertIn("independent payroll-tax deposit export/source", plan["critical_question"])

    def test_us_discovery_does_not_reconcile_one_row_as_two_sources(self) -> None:
        plan = build_us_discovery_plan([
            {
                "vendor_id": "V-1", "paid_amount": "1250.00", "ein": "12-3456789",
                "w9_on_file": "Y", "file": "combined.csv",
            },
        ])
        contractor = plan["recommended_next_checks"][0]
        self.assertEqual(contractor["status"], "needs_evidence")
        self.assertEqual(plan["evidence_inventory"]["vendor_master_or_w9"]["sources"], [{"file": "combined.csv", "row": "?"}])
        self.assertEqual(plan["evidence_inventory"]["contractor_payments"]["sources"], [{"file": "combined.csv", "row": "?"}])

    def test_us_discovery_blank_source_uses_input_file_fallback(self) -> None:
        plan = build_us_discovery_plan([
            {"Date": "2026-01-03", "Amount": "42.00", "Merchant": "Cloud Tools", "_source_file": "", "source_file": "mapped-bank.csv"},
        ])
        self.assertEqual(plan["evidence_inventory"]["bank_activity"]["sources"], [{"file": "mapped-bank.csv", "row": "?"}])

    def test_us_discovery_trusts_identity_for_canonical_and_blank_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "combined.json"
            source.write_text(json.dumps([
                {"vendor_id": "V-1", "vendor_name": "Example Vendor", "w9_on_file": "N",
                 "_source_file": "vendors.csv", "_source_row": 1},
                {"vendor_id": "V-1", "paid_amount": "1250.00"},
            ]), encoding="utf-8")
            self.assertTrue(all("_input_identity" not in row for row in load_records(source)))
            rows = load_records(source, include_input_identity=True)

        self.assertEqual({row["_input_identity"] for row in rows}, {str(source.resolve())})
        contractor = build_us_discovery_plan(rows)["recommended_next_checks"][0]
        self.assertEqual(contractor["status"], "needs_evidence")

    def test_us_discovery_requires_payment_context_and_a_real_amount(self) -> None:
        plan = build_us_discovery_plan([
            {"Date": "2026-01-03", "Amount": "42.00", "Merchant": "Cloud Tools"},
            {"Name": "Example Services", "Amount": "1250.00"},
            {"Contractor": "Example Services", "Amount": "not supplied"},
            {"Date": "2026-01-03", "Amount": "not supplied", "Merchant": "Bad amount"},
        ])
        evidence = plan["evidence_inventory"]
        self.assertEqual(evidence["bank_activity"]["row_count"], 1)
        self.assertEqual(evidence["contractor_payments"]["row_count"], 0)
        self.assertIsNone(plan["critical_question"])

    def test_discovery_routes_the_newer_inputs(self) -> None:
        us_payroll = {"employer": "Acme", "period": "2026-Q1", "federal_tax": "1000", "file": "payroll.csv"}
        cases: list[tuple[str, str, list[dict[str, str]], list[str]]] = [
            ("UK", "vat-registration", [{"entity": "Shop", "period": "2026-05", "taxable_supplies": "9000", "file": "sales.csv"}], ["--revenue"]),
            ("UK", "vat-registration", [{"evidence_role": "uk_revenue", "entity": "Shop", "period": "2026-05", "amount": "9000", "file": "sales.csv"}], ["--revenue"]),
            ("UK", "corporation-tax", [{"entity": "Shop", "taxable_profits": "100000", "period_end": "2026-12-31", "file": "ct.csv"}], ["--tax-summary"]),
            ("AE", "vat-registration", [{"entity": "Shop", "period": "2026-05", "taxable_supplies": "9000", "file": "sales.csv"}], ["--revenue"]),
            ("US", "form-941-returns", [us_payroll, {"period": "2026-Q1", "form": "941", "total_tax": "2530", "file": "941.csv"}], ["--payroll-register", "--form-941-returns"]),
            ("US", "corporate-tax", [{"entity": "Acme", "tax_classification": "C corporation", "taxable_income": "100000", "file": "tax.csv"}], ["--tax-summary"]),
            ("US", "mileage", [{"trip_date": "2026-05-01", "miles": "12", "trip_type": "business", "file": "trips.csv"}], ["--mileage"]),
        ]
        for country, focus, rows, flags in cases:
            with self.subTest(country=country, focus=focus):
                missing = build_country_discovery_plan([], jurisdiction=country, focus=focus)
                self.assertIsNone(missing["next_check"])
                self.assertTrue(missing["critical_question"].startswith("Please provide "))
                plan = build_country_discovery_plan(rows, jurisdiction=country, focus=focus)
                self.assertEqual(plan["next_check"]["routes"][0]["input_flags"], flags)
        # A tax summary is not a vendor list, and a return is not a deposit.
        counts = build_us_discovery_plan([cases[5][2][0], cases[4][2][1]])["input_summary"]
        self.assertEqual((counts["vendor_master_or_w9"], counts["form_941_deposits"], counts["us_tax_summary"], counts["form_941_returns"]), (0, 0, 1, 1))
        same_file = build_us_discovery_plan([us_payroll, {**cases[4][2][1], "file": "payroll.csv"}], focus="form-941-returns")
        self.assertIsNone(same_file["next_check"])
        self.assertIn("source other than the payroll register", same_file["critical_question"])

    def test_command_guide_lists_every_country_flag(self) -> None:
        guide = (REPO_ROOT / "references" / "cli-routing.md").read_text(encoding="utf-8").splitlines()
        for command in ("uk-audit", "uae-audit", "us-audit"):
            shown = subprocess.run([sys.executable, "-B", str(SCRIPTS_DIR / "verify_checks.py"), command, "--help"], capture_output=True, text=True, encoding="utf-8", timeout=60)
            flags = set(re.findall(r"--[a-z0-9-]+", shown.stdout)) - {"--help"}
            row = next(text for text in guide if f"verify_checks.py {command} " in text)
            listed = set(re.findall(r"--[a-z0-9-]+", row))
            self.assertTrue(listed <= flags, listed - flags)
            # These work the same way for every check and are described once elsewhere in the guide.
            shared = {"--out", "--task-id", "--profile-dir", "--scope-json", "--allow-non-private-dir", "--max-stdout-findings", "--store-dir", "--company-id", "--force-rerun"}
            self.assertEqual(flags - shared - listed, set(), command)

    def test_us_discovery_recognizes_w9_contractor_and_payroll_exports(self) -> None:
        plan = build_us_discovery_plan([
            {"Name": "Acme Services", "Business Name": "Acme Services LLC", "TIN": "12-3456789", "mapped_file": "w9.csv"},
            {"Contractor Name": "Acme Services", "Gross Amount": "1250.00", "Payment Date": "2026-01-15", "input_file": "contractors.csv"},
            {"Pay Date": "2026-01-31", "Federal Income Tax": "400.00", "input_file": "payroll.csv"},
        ])
        inventory = plan["evidence_inventory"]
        self.assertEqual(inventory["vendor_master_or_w9"]["row_count"], 1)
        self.assertEqual(inventory["contractor_payments"]["row_count"], 1)
        self.assertEqual(inventory["payroll_register"]["row_count"], 1)
        self.assertEqual(inventory["vendor_master_or_w9"]["sources"], [{"file": "w9.csv", "row": "?"}])
        self.assertEqual(inventory["contractor_payments"]["sources"], [{"file": "contractors.csv", "row": "?"}])
        self.assertEqual(inventory["payroll_register"]["sources"], [{"file": "payroll.csv", "row": "?"}])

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
                {"entity": "UK Co", "vat_number": "GB434031494"},
                {"entity": "UAE Co", "trn": "100123456789012"},
                {"entity": "US Co", "ein": "12-3456789"},
            ]
        )
        self.assertEqual(res["active_jurisdictions"], ["IN", "UK", "AE", "US"])
        self.assertFalse(res["universal_only"])

    def test_uk_standalone_checks_and_titles(self) -> None:
        self.assertTrue(is_valid_uk_vat("GB434031494"))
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
                {"file": "vp.csv", "row": 2, "vendor_id": "V1", "vendor_name": "Solo LLC", "paid_amount": "1200.00", "payment_date": "2025-11-03", "currency": "USD"},
                {"file": "vp.csv", "row": 3, "vendor_id": "V2", "vendor_name": "Cloud Corp", "paid_amount": "5000.00", "payment_date": "2025-11-04", "currency": "USD"},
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

    def test_map_table_currency_and_column_hints_for_uk_uae_us(self) -> None:
        uk_headers = ["Contact Name", "VAT Number", "BACS Ref", "Net Amount", "VAT Amount"]
        uk_map, _ = _suggest_column_mapping(uk_headers, [])
        self.assertEqual(uk_map["vendor_name"], "Contact Name")
        self.assertEqual(uk_map["tax_id"], "VAT Number")
        self.assertEqual(uk_map["payment_id"], "BACS Ref")
        self.assertEqual(uk_map["taxable_value"], "Net Amount")
        self.assertEqual(uk_map["total_tax"], "VAT Amount")
        self.assertEqual(_suggest_currency_hint(uk_headers, [{"BACS Ref": "Faster Payments 101"}]), "GBP")

        uae_headers = ["Vendor Name", "TRN", "Amount"]
        self.assertEqual(_suggest_currency_hint(uae_headers, [{"Amount": "AED 10500.00"}]), "AED")
        self.assertEqual(_suggest_currency_hint(["WPS", "TRN", "Amount"], []), "AED")

        us_headers = ["Payee Name", "EIN", "ACH Trace", "Sales Tax Collected"]
        us_map, _ = _suggest_column_mapping(us_headers, [])
        self.assertEqual(us_map["vendor_name"], "Payee Name")
        self.assertEqual(us_map["tax_id"], "EIN")
        self.assertEqual(us_map["payment_id"], "ACH Trace")
        self.assertEqual(us_map["total_tax"], "Sales Tax Collected")
        self.assertEqual(_suggest_currency_hint(us_headers, [{"ACH Trace": "ACH-99"}]), "USD")

    def test_triage_correlates_uk_vat_uae_trn_and_us_ein_across_modules(self) -> None:
        self.assertEqual(_infer_check_family("", "uk_invalid_vat_number"), "uk_audit")
        self.assertEqual(_infer_check_family("", "uae_wps_salary_mismatch"), "uae_audit")
        self.assertEqual(_infer_check_family("", "us_sales_tax_mismatch"), "us_audit")
        self.assertEqual(_infer_check_family("", "process_gap_unapproved_disbursement"), "process_gaps")

        raw_items = [
            {"kind": "exact_duplicate_invoice_or_payment", "vendor_id": "V-UK1", "vendor_name": "London Ops Ltd", "vat_number": "GB123456789"},
            {"kind": "round_sum_high_value_anomalies", "vendor_id": "V-UK1", "vendor_name": "London Ops Ltd"},
            {"kind": "uk_invalid_vat_number", "vat_number": "GB123456789", "invoice_id": "UK-1"},
            {"kind": "exact_duplicate_invoice_or_payment", "vendor_id": "V-AE1", "vendor_name": "Dubai Fleet LLC", "trn": "100123456789012"},
            {"kind": "round_sum_high_value_anomalies", "vendor_id": "V-AE1", "vendor_name": "Dubai Fleet LLC"},
            {"kind": "uae_vat_rate_anomaly", "trn": "100123456789012", "invoice_id": "AE-1"},
            {"kind": "exact_duplicate_invoice_or_payment", "vendor_id": "V-US1", "vendor_name": "Austin Solo LLC", "ein": "07-1234567"},
            {"kind": "round_sum_high_value_anomalies", "vendor_id": "V-US1", "vendor_name": "Austin Solo LLC"},
            {"kind": "us_invalid_ein", "ein": "07-1234567", "vendor_name": "Austin Solo LLC"},
        ]
        case_findings = [{"id": f"F-{i}", "check_kind": r["kind"]} for i, r in enumerate(raw_items, 1)]
        corr = _compute_detective_correlations(raw_items, case_findings, {})
        convergences = {c["entity_key"]: c for c in corr["entity_convergence"]}
        self.assertIn("ID:V-UK1", convergences)
        self.assertIn("ID:V-AE1", convergences)
        self.assertIn("ID:V-US1", convergences)
        self.assertEqual(set(convergences["ID:V-UK1"]["distinct_check_families"]), {"duplicates", "forensics", "uk_audit"})
        self.assertEqual(set(convergences["ID:V-AE1"]["distinct_check_families"]), {"duplicates", "forensics", "uae_audit"})
        self.assertEqual(set(convergences["ID:V-US1"]["distinct_check_families"]), {"duplicates", "forensics", "us_audit"})


if __name__ == "__main__":
    unittest.main()
