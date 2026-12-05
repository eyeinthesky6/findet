#!/usr/bin/env python3
"""Unit tests for post-termination / resigned employee payroll detection and F&F lookalike guards."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from checks.forensics import check_forensic_red_flags  # noqa: E402


class TestPostTerminationPayroll(unittest.TestCase):
    def test_flags_salary_after_resignation_and_filters_fnf_settlement(self) -> None:
        employees = [
            {
                "employee_id": "EMP-101",
                "employee_name": "Rohan Kulkarni",
                "status": "resigned",
                "exit_date": "2026-03-31",
                "bank_account": "9988776655",
                "salary": "75000",
                "currency": "INR",
                "_source_file": "employees.csv",
                "_source_row": 2,
            },
            {
                "employee_id": "EMP-102",
                "employee_name": "Meera Nair",
                "status": "resigned",
                "exit_date": "2026-04-15",
                "bank_account": "1122334455",
                "salary": "60000",
                "currency": "INR",
                "_source_file": "employees.csv",
                "_source_row": 3,
            },
        ]
        payments = [
            # Delayed Gratuity / F&F 65 days after exit_date for EMP-102 -> must be filtered into lookalikes_filtered (not flagged as fraud!)
            {
                "payment_id": "PAY-1",
                "date": "2026-06-19",
                "amount": "85000",
                "currency": "INR",
                "vendor_name": "Meera Nair",
                "beneficiary_account": "1122334455",
                "category": "Payroll",
                "memo": "Delayed Gratuity and Full and Final Settlement",
                "_source_file": "payments.csv",
                "_source_row": 2,
            },
            # Post-termination monthly salary 60+ days after exit_date for EMP-101 -> MUST flag
            {
                "payment_id": "PAY-2",
                "date": "2026-05-31",
                "amount": "75000",
                "currency": "INR",
                "vendor_name": "Rohan Kulkarni",
                "beneficiary_account": "9988776655",
                "category": "Payroll",
                "memo": "Monthly Salary May 2026",
                "_source_file": "payments.csv",
                "_source_row": 3,
            },
        ]
        res = check_forensic_red_flags(
            payments=payments,
            employees=employees,
            default_currency="INR",
        )
        post_findings = [f for f in res["findings"] if f["kind"] == "post_termination_payroll_payment"]
        self.assertEqual(len(post_findings), 1)
        self.assertEqual(post_findings[0]["employee_id"], "EMP-101")
        self.assertEqual(post_findings[0]["excess_amount"], "75000.00")
        self.assertEqual(post_findings[0]["status"], "verified_discrepancy")

        post_lookalikes = [lk for lk in res["lookalikes_filtered"] if lk["kind"] == "post_termination_payroll_payment"]
        self.assertEqual(len(post_lookalikes), 1)
        self.assertEqual(post_lookalikes[0]["employee_id"], "EMP-102")


if __name__ == "__main__":
    unittest.main()
