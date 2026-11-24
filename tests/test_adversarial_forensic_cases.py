#!/usr/bin/env python3
"""Adversarial financial forensic stress suite.

Tests complex adversarial evasion patterns:
1. Multi-hop circular fund flows with intermediary commission haircuts (3-hop & 4-hop rings).
2. Lapping schemes (teeming and lading, rapid pass-through layering siphoning, and split drains).
3. Staggered period-end credit note washes (quarter-end revenue inflation & post-closing reversals).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from checks.forensics import check_forensic_red_flags  # noqa: E402
from checks.matching import check_invoice_payment_matching  # noqa: E402


class TestAdversarialForensicCases(unittest.TestCase):
    """Stress tests for multi-hop circular flows, lapping schemes, and credit note washes."""

    # =========================================================================
    # Group 1: Multi-Hop Circular Flow with Haircuts
    # =========================================================================

    def test_three_hop_circular_ring_with_commission_haircuts(self) -> None:
        """3-hop circular flow (A -> B -> C -> A) with 3% commission haircuts at each hop."""
        # Alpha Corp -> Beta Traders -> Gamma Logistics -> Alpha Corp
        # Outflow 1: 1,000,000 on 2024-03-01
        # Outflow 2:   970,000 (3% haircut) on 2024-03-05
        # Outflow 3:   940,000 (3% haircut) on 2024-03-10
        # Conservation: 940,000 / 1,000,000 = 94% (>= 80% threshold)
        # Span: 9 days (<= 30 days window)
        payments: list[dict[str, Any]] = [
            {
                "id": "TX-001",
                "date": "2024-03-01",
                "amount": "1000000.00",
                "currency": "INR",
                "source_party": "Alpha Corp",
                "vendor_name": "Beta Traders",
            },
            {
                "id": "TX-002",
                "date": "2024-03-05",
                "amount": "970000.00",
                "currency": "INR",
                "source_party": "Beta Traders",
                "vendor_name": "Gamma Logistics",
            },
            {
                "id": "TX-003",
                "date": "2024-03-10",
                "amount": "940000.00",
                "currency": "INR",
                "source_party": "Gamma Logistics",
                "vendor_name": "Alpha Corp",
            },
        ]

        result = check_forensic_red_flags(payments=payments, default_currency="INR")
        findings = result["findings"]

        ring_findings = [f for f in findings if f.get("kind") == "circular_fund_flow_ring"]
        self.assertEqual(len(ring_findings), 1, "Expected exactly 1 circular fund flow ring finding.")

        rf = ring_findings[0]
        self.assertEqual(rf["status"], "corroborated_suspicion")
        self.assertEqual(rf["evidence_confidence"], "high")
        self.assertEqual(rf["currency"], "INR")

        parties = rf["ring_parties"]
        self.assertEqual(len(parties), 3)
        self.assertIn("Alpha Corp", parties)
        self.assertIn("Beta Traders", parties)
        self.assertIn("Gamma Logistics", parties)

        # Check calculation text reports exact transfer band and span days
        calc = rf["calculation"]
        self.assertIn("3-hop circular fund-flow ring", calc)
        self.assertIn("over 9d", calc)
        self.assertIn("940000.00..1000000.00", calc)

    def test_four_hop_circular_ring_cascading_haircuts(self) -> None:
        """4-hop circular flow (A -> B -> C -> D -> A) with cascading commission haircuts."""
        # A -> B: 2,500,000 on 2024-03-02
        # B -> C: 2,400,000 on 2024-03-06
        # C -> D: 2,300,000 on 2024-03-12
        # D -> A: 2,200,000 on 2024-03-18
        # Conservation: 2,200,000 / 2,500,000 = 88% (>= 80%)
        # Span: 16 days (<= 30 days)
        payments: list[dict[str, Any]] = [
            {
                "id": "TX-101",
                "date": "2024-03-02",
                "amount": "2500000.00",
                "currency": "INR",
                "source_party": "Apex Holdings",
                "vendor_name": "Beacon Trade",
            },
            {
                "id": "TX-102",
                "date": "2024-03-06",
                "amount": "2400000.00",
                "currency": "INR",
                "source_party": "Beacon Trade",
                "vendor_name": "Crestline Corp",
            },
            {
                "id": "TX-103",
                "date": "2024-03-12",
                "amount": "2300000.00",
                "currency": "INR",
                "source_party": "Crestline Corp",
                "vendor_name": "Delta Ventures",
            },
            {
                "id": "TX-104",
                "date": "2024-03-18",
                "amount": "2200000.00",
                "currency": "INR",
                "source_party": "Delta Ventures",
                "vendor_name": "Apex Holdings",
            },
        ]

        result = check_forensic_red_flags(payments=payments, default_currency="INR")
        ring_findings = [f for f in result["findings"] if f.get("kind") == "circular_fund_flow_ring"]

        self.assertEqual(len(ring_findings), 1)
        rf = ring_findings[0]
        self.assertEqual(len(rf["ring_parties"]), 4)
        self.assertIn("4-hop circular fund-flow ring", rf["calculation"])
        self.assertIn("over 16d", rf["calculation"])

    def test_circular_flow_exceeding_haircut_threshold_negative_control(self) -> None:
        """Haircut exceeds 20% limit (30% loss, 70% conservation); must NOT be flagged as ring."""
        # A -> B -> C -> A
        # Outflow 1: 1,000,000 on 2024-03-01
        # Outflow 2:   850,000 on 2024-03-05
        # Outflow 3:   700,000 on 2024-03-10
        # Conservation: 700,000 / 1,000,000 = 70% (< 80%)
        payments: list[dict[str, Any]] = [
            {
                "id": "TX-201",
                "date": "2024-03-01",
                "amount": "1000000.00",
                "currency": "INR",
                "source_party": "Alpha Corp",
                "vendor_name": "Beta Traders",
            },
            {
                "id": "TX-202",
                "date": "2024-03-05",
                "amount": "850000.00",
                "currency": "INR",
                "source_party": "Beta Traders",
                "vendor_name": "Gamma Logistics",
            },
            {
                "id": "TX-203",
                "date": "2024-03-10",
                "amount": "700000.00",
                "currency": "INR",
                "source_party": "Gamma Logistics",
                "vendor_name": "Alpha Corp",
            },
        ]

        result = check_forensic_red_flags(payments=payments, default_currency="INR")
        ring_findings = [f for f in result["findings"] if f.get("kind") == "circular_fund_flow_ring"]
        self.assertEqual(len(ring_findings), 0, "Violates >= 80% conservation; must not flag as circular ring.")

    def test_circular_flow_outside_30_day_window_negative_control(self) -> None:
        """Circular flow spanning 45 days exceeds 30-day temporal window; must NOT flag as ring."""
        payments: list[dict[str, Any]] = [
            {
                "id": "TX-301",
                "date": "2024-01-01",
                "amount": "1000000.00",
                "currency": "INR",
                "source_party": "Alpha Corp",
                "vendor_name": "Beta Traders",
            },
            {
                "id": "TX-302",
                "date": "2024-01-20",
                "amount": "980000.00",
                "currency": "INR",
                "source_party": "Beta Traders",
                "vendor_name": "Gamma Logistics",
            },
            {
                "id": "TX-303",
                "date": "2024-02-15",  # 45 days from 2024-01-01
                "amount": "970000.00",
                "currency": "INR",
                "source_party": "Gamma Logistics",
                "vendor_name": "Alpha Corp",
            },
        ]

        result = check_forensic_red_flags(payments=payments, default_currency="INR")
        ring_findings = [f for f in result["findings"] if f.get("kind") == "circular_fund_flow_ring"]
        self.assertEqual(len(ring_findings), 0, "Spans 45 days (> 30d window); must not flag as circular ring.")

    # =========================================================================
    # Group 2: Lapping Schemes & Intercepted Remittance Siphoning
    # =========================================================================

    def test_lapping_single_outflow_rapid_pass_through_siphoning(self) -> None:
        """Inflow received from customer is immediately siphoned within 24h to an unrelated entity."""
        inflows: list[dict[str, Any]] = [
            {
                "id": "INF-401",
                "date": "2024-04-10",
                "amount": "1500000.00",
                "currency": "INR",
                "party": "Acme Retail Enterprises",
            }
        ]

        payments: list[dict[str, Any]] = [
            {
                "id": "PAY-401",
                "date": "2024-04-11",
                "amount": "1480000.00",
                "currency": "INR",
                "vendor_name": "Shadow Holdings Pvt Ltd",
                "memo": "Consulting advisory remittance",
            }
        ]

        result = check_forensic_red_flags(payments=payments, inflows=inflows, default_currency="INR")
        findings = result["findings"]

        siphon_findings = [f for f in findings if f.get("kind") == "pass_through_layering_siphoning"]
        self.assertEqual(len(siphon_findings), 1, "Expected pass-through layering siphoning finding.")

        sf = siphon_findings[0]
        self.assertEqual(sf["status"], "corroborated_suspicion")
        self.assertEqual(sf["evidence_confidence"], "high")
        self.assertEqual(sf["inflow_party"], "Acme Retail Enterprises")
        self.assertEqual(sf["outflow_vendor_name"], "Shadow Holdings Pvt Ltd")
        self.assertEqual(sf["max_lag_days"], 1)
        self.assertEqual(sf["pass_through_ratio_pct"], "98.67")

    def test_lapping_split_multi_outflow_drain(self) -> None:
        """Customer collection is drained via 2 rapid payments within 48 hours to the same shell entity."""
        inflows: list[dict[str, Any]] = [
            {
                "id": "INF-501",
                "date": "2024-04-15",
                "amount": "2000000.00",
                "currency": "INR",
                "party": "Zenith Commercial Corp",
            }
        ]

        payments: list[dict[str, Any]] = [
            {
                "id": "PAY-501",
                "date": "2024-04-16",
                "amount": "1000000.00",
                "currency": "INR",
                "vendor_name": "Nexus Shell Services",
                "vendor_key": "nexus_shell",
                "memo": "Vendor advance tranche 1",
            },
            {
                "id": "PAY-502",
                "date": "2024-04-17",
                "amount": "950000.00",
                "currency": "INR",
                "vendor_name": "Nexus Shell Services",
                "vendor_key": "nexus_shell",
                "memo": "Vendor advance tranche 2",
            },
        ]

        result = check_forensic_red_flags(payments=payments, inflows=inflows, default_currency="INR")
        siphon_findings = [f for f in result["findings"] if f.get("kind") == "pass_through_layering_siphoning"]

        self.assertEqual(len(siphon_findings), 1)
        sf = siphon_findings[0]
        self.assertEqual(sf["inflow_party"], "Zenith Commercial Corp")
        self.assertEqual(sf["outflow_vendor_name"], "Nexus Shell Services")
        self.assertEqual(sf["max_lag_days"], 2)
        # Total drained = 1,950,000 / 2,000,000 = 97.50%
        self.assertEqual(sf["pass_through_ratio_pct"], "97.50")
        self.assertEqual(len(sf["outflow_ids"]), 2)

    def test_lapping_routine_statutory_payment_negative_control(self) -> None:
        """Inflow followed by rapid outflow for statutory tax challan must NOT be flagged as siphoning."""
        inflows: list[dict[str, Any]] = [
            {
                "id": "INF-601",
                "date": "2024-04-10",
                "amount": "500000.00",
                "currency": "INR",
                "party": "Client Retainer Payer",
            }
        ]

        payments: list[dict[str, Any]] = [
            {
                "id": "PAY-601",
                "date": "2024-04-11",
                "amount": "495000.00",
                "currency": "INR",
                "vendor_name": "Goods and Services Tax Challan",
                "memo": "Monthly GSTR-3B GST payment",
                "category": "Statutory Taxes",
            }
        ]

        result = check_forensic_red_flags(payments=payments, inflows=inflows, default_currency="INR")
        siphon_findings = [f for f in result["findings"] if f.get("kind") == "pass_through_layering_siphoning"]
        self.assertEqual(len(siphon_findings), 0, "Statutory tax payment must not be flagged as pass-through siphoning.")

    # =========================================================================
    # Group 3: Staggered Credit Note Washes
    # =========================================================================

    def test_staggered_period_end_credit_note_washing(self) -> None:
        """Quarter-end revenue invoice reversed >50% via 3 staggered credit notes in opening 15d of next quarter."""
        # Invoice booked on 2024-03-29 (quarter-end window) for 3,000,000.
        # Three credit notes issued in early April (opening window):
        # CN-1: 800,000 on 2024-04-04
        # CN-2: 800,000 on 2024-04-12
        # CN-3: 800,000 on 2024-04-22
        # Total washed: 2,400,000 (80% >= 50% threshold)
        invoices: list[dict[str, Any]] = [
            {
                "id": "INV-701",
                "invoice_no": "INV-2024-701",
                "date": "2024-03-29",
                "amount": "3000000.00",
                "currency": "INR",
                "vendor_name": "Vertex Supplies Ltd",
            },
            {
                "id": "CN-701",
                "invoice_no": "CN-2024-701",
                "invoice_ref": "INV-2024-701",
                "date": "2024-04-04",
                "amount": "-800000.00",
                "currency": "INR",
                "vendor_name": "Vertex Supplies Ltd",
            },
            {
                "id": "CN-702",
                "invoice_no": "CN-2024-702",
                "invoice_ref": "INV-2024-701",
                "date": "2024-04-12",
                "amount": "-800000.00",
                "currency": "INR",
                "vendor_name": "Vertex Supplies Ltd",
            },
            {
                "id": "CN-703",
                "invoice_no": "CN-2024-703",
                "invoice_ref": "INV-2024-701",
                "date": "2024-04-22",
                "amount": "-800000.00",
                "currency": "INR",
                "vendor_name": "Vertex Supplies Ltd",
            },
        ]

        payments: list[dict[str, Any]] = [
            {
                "id": "PAY-701",
                "date": "2024-04-30",
                "amount": "600000.00",
                "currency": "INR",
                "vendor_name": "Vertex Supplies Ltd",
                "invoice_ref": "INV-2024-701",
            }
        ]

        result = check_invoice_payment_matching(invoices=invoices, payments=payments, default_currency="INR")
        findings = result["findings"]

        wash_findings = [f for f in findings if f.get("kind") == "period_end_credit_note_washing"]
        self.assertEqual(len(wash_findings), 1, "Expected period-end credit note washing finding.")

        wf = wash_findings[0]
        self.assertEqual(wf["status"], "corroborated_suspicion")
        self.assertEqual(wf["evidence_confidence"], "high")
        self.assertEqual(wf["invoice_id"], "INV-2024-701")
        self.assertEqual(len(wf["credit_note_ids"]), 3)
        self.assertIn("CN-2024-701", wf["credit_note_ids"])
        self.assertIn("CN-2024-702", wf["credit_note_ids"])
        self.assertIn("CN-2024-703", wf["credit_note_ids"])

        # Check net payable calculation and 80.00% reversal ratio
        calc = wf["calculation"]
        self.assertIn("reversed 80.00%", calc)
        self.assertIn("INR 2400000.00", calc)

        # Lookalikes should record credit note netting for all 3 partial reductions
        lookalikes = result["lookalikes_filtered"]
        cn_netted = [lk for lk in lookalikes if lk.get("kind") == "credit_note_netted"]
        self.assertEqual(len(cn_netted), 3)

    def test_credit_note_exceeding_remaining_invoice_balance(self) -> None:
        """Credit note referencing invoice exceeds the gross invoice amount."""
        invoices: list[dict[str, Any]] = [
            {
                "id": "INV-801",
                "invoice_no": "INV-2024-801",
                "date": "2024-03-10",
                "amount": "1000000.00",
                "currency": "INR",
                "vendor_name": "Horizon Trading",
            },
            {
                "id": "CN-801",
                "invoice_no": "CN-2024-801",
                "invoice_ref": "INV-2024-801",
                "date": "2024-03-20",
                "amount": "-1250000.00",  # Exceeds by 250,000
                "currency": "INR",
                "vendor_name": "Horizon Trading",
            },
        ]

        payments: list[dict[str, Any]] = [
            {
                "id": "PAY-801",
                "date": "2024-03-31",
                "amount": "50000.00",
                "currency": "INR",
                "vendor_name": "Other Vendor",
            }
        ]

        result = check_invoice_payment_matching(invoices=invoices, payments=payments, default_currency="INR")
        findings = result["findings"]

        exceed_findings = [f for f in findings if f.get("kind") == "credit_note_exceeds_invoice"]
        self.assertEqual(len(exceed_findings), 1)

        ef = exceed_findings[0]
        self.assertEqual(ef["status"], "verified_discrepancy")
        self.assertEqual(ef["evidence_confidence"], "high")
        self.assertEqual(ef["excess_amount"], "250000.00")
        self.assertEqual(ef["invoice_id"], "INV-2024-801")
        self.assertEqual(ef["credit_note_id"], "CN-2024-801")

    def test_legitimate_mid_quarter_partial_credit_note_negative_control(self) -> None:
        """Routine mid-quarter 10% rebate credit note must NOT be flagged as washing."""
        invoices: list[dict[str, Any]] = [
            {
                "id": "INV-901",
                "invoice_no": "INV-2024-901",
                "date": "2024-01-15",  # Mid-quarter
                "amount": "500000.00",
                "currency": "INR",
                "vendor_name": "Reliable Parts Pvt Ltd",
            },
            {
                "id": "CN-901",
                "invoice_no": "CN-2024-901",
                "invoice_ref": "INV-2024-901",
                "date": "2024-01-30",
                "amount": "-50000.00",  # 10% commercial rebate
                "currency": "INR",
                "vendor_name": "Reliable Parts Pvt Ltd",
            },
        ]

        payments: list[dict[str, Any]] = [
            {
                "id": "PAY-901",
                "date": "2024-02-15",
                "amount": "450000.00",  # Net payable settled
                "currency": "INR",
                "vendor_name": "Reliable Parts Pvt Ltd",
                "invoice_ref": "INV-2024-901",
            }
        ]

        result = check_invoice_payment_matching(invoices=invoices, payments=payments, default_currency="INR")
        findings = result["findings"]

        wash_findings = [f for f in findings if f.get("kind") == "period_end_credit_note_washing"]
        self.assertEqual(len(wash_findings), 0, "Mid-quarter routine rebate must not be flagged as washing.")

        # Payment should match net balance
        lookalikes = result["lookalikes_filtered"]
        cn_netted = [lk for lk in lookalikes if lk.get("kind") == "credit_note_netted"]
        self.assertEqual(len(cn_netted), 1)


if __name__ == "__main__":
    unittest.main()
