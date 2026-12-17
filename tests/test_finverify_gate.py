"""Regression tests for Issue #1 5-dimension FinVerify integration in case_manager and review_report."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from decimal import localcontext
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
import sys  # noqa: E402

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from case_manager import CaseError, _validate_finding_payload, build_parser, cmd_add_evidence, cmd_init, cmd_log, cmd_report, cmd_upsert_finding  # noqa: E402
from review_report import review_case_deliverables  # noqa: E402
from finverify import VALID_CHECK_DIMENSIONS, VALID_DIMENSION_OUTCOMES, VALID_FINVERIFY_VERDICTS, verify_finding_against_sources


class TestFinVerifyGate(unittest.TestCase):
    def test_formula_grounding_keeps_sign_grouping_and_units(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, FINDET_WORKSPACE=tmp):
            case, _ = self._setup_case(Path(tmp).resolve(), rows_csv=(
                "record_id,entity_id,period,amount,currency_code\n"
                'A,E,2026-03,-10,INR\nB,E,2026-03,10,USD\nC,E,2026-03,"1,0",INR\n'
                "D,E,2026-03,10,INR\nE,Other,2026-03,10,INR\n"))
            for row, key, reason in ((2, "A", "source"), (3, "B", "units"), (4, "C", "source"),
                                     (6, "E", "units"), (5, "D", "")):
                result = self._upsert_and_review(case, {
                    "id": "F-ONE", "title": "Review signed amount", "status": "verified_discrepancy",
                    "evidence_confidence": "high", "financial_impact": "10", "currency": "INR",
                    "summary": "Compare the posted charge with the ledger.",
                    "citations": [{"file": "ledger.csv", "row": row, "record_id": key}],
                    "alternative_explanations": ["A credit may have been applied."],
                    "evidence_verification": {
                        "entity": "E", "period": "2026-03", "currency": "INR",
                        "formula": {"op": "sum_check", "parts": ["10"], "expected": "10"},
                        "checks": dict.fromkeys(VALID_CHECK_DIMENSIONS, "pass"), "verdict": "verified",
                    },
                })
                if reason:
                    self.assertFalse(result["passed"], key)
                    self.assertTrue(any(msg.startswith(reason + ":") for err in result["errors"]
                                        for msg in err.get("reasons", [])), result["errors"])
                else:
                    self.assertTrue(result["passed"], result["errors"])

    def test_formula_results_use_exact_inputs_and_fail_closed(self) -> None:
        def outcome(formula: dict[str, Any]) -> str:
            finding = {"evidence_verification": {"formula": formula, "checks": {}, "verdict": "verified"}}
            review = verify_finding_against_sources(
                finding, cited_row_dicts=[{"amount": "1e29", "reversal": "-1e29", "delta": "1"}],
                cited_cell_sets=[], all_citations_located=True)
            return str(review["verdict"])

        large = {"op": "sum_check", "parts": ["1e29", "1", "-1e29"]}
        self.assertEqual(outcome(dict(large, expected="1")), "verified")
        self.assertEqual(outcome(dict(large, expected="0")), "contradicted")
        for bad in ("NaN", "sNaN", "Infinity", "1,0", False, 1.0):
            self.assertNotEqual(outcome({"op": "sum_check", "parts": [bad], "expected": bad}), "verified")
        for bad_parts in ("1", True, {"1": 1}):
            self.assertNotEqual(outcome({"op": "sum_check", "parts": bad_parts, "expected": "1"}), "verified")
        with localcontext() as ctx:
            ctx.prec = 4
            invalid_places: tuple[object, ...] = (None, "bad", True, {}, -1)
            for places in invalid_places:
                self.assertNotEqual(outcome({"op": "ratio_pct", "numerator": "1", "denominator": "1",
                                             "claimed_result": "100", "places": places}), "verified")
            self.assertEqual(outcome({"op": "ratio_pct", "numerator": "1", "denominator": "1",
                                      "claimed_result": "100"}), "verified")

    def test_playbook_distinguishes_checks_from_final_verdict(self) -> None:
        guide = (REPO_ROOT / "playbooks" / "monthly-founder-review.md").read_text(encoding="utf-8")
        checks, verdict = guide.split("Give each check one of ", 1)[1].split(". Use ", 1)
        for value in VALID_DIMENSION_OUTCOMES:
            self.assertIn(f"`{value}`", checks)
        for value in VALID_FINVERIFY_VERDICTS:
            self.assertNotIn(f"`{value}`", checks)
            self.assertIn(f"`{value}`", verdict.split("evidence_verification.verdict")[0])

    def _setup_case(self, root: Path, *, rows_csv: str) -> tuple[Path, Path]:
        case_dir = root / "case"
        ev_dir = root / "ev"
        ev_dir.mkdir()
        src = ev_dir / "ledger.csv"
        src.write_text(rows_csv, encoding="utf-8")

        parser = build_parser()
        cmd_init(parser.parse_args([
            "init", "--case-dir", str(case_dir), "--case-id", "fv-1", "--title", "FinVerify Gate Test",
            "--concern", "Check findings", "--period", "2026-03", "--business", "Services",
            "--objective", "Verify 5 dimensions", "--authorized-root", str(ev_dir), "--allow-non-private-dir",
        ]))
        cmd_add_evidence(parser.parse_args([
            "add-evidence", "--case-dir", str(case_dir), "--file", str(src), "--source-owner", "finance",
            "--period", "2026-03", "--independence", "independent_financial",
        ]))
        cmd_log(parser.parse_args([
            "log", "--case-dir", str(case_dir), "--action", "verify_fpa-audit",
            "--inputs-json", json.dumps([str(src)]), "--summary", "Verified ledger CSV",
        ]))
        return case_dir, src

    def _upsert_and_review(self, case_dir: Path, finding: dict[str, Any]) -> dict[str, Any]:
        parser = build_parser()
        fpath = case_dir / "working" / "finding.json"
        fpath.write_text(json.dumps(finding), encoding="utf-8")
        cmd_upsert_finding(parser.parse_args(["upsert-finding", "--case-dir", str(case_dir), "--json-file", str(fpath)]))
        cmd_report(parser.parse_args(["report", "--case-dir", str(case_dir)]))
        return review_case_deliverables(case_dir=case_dir, markdown_only=True, log_review=False)

    def test_valid_five_dimension_finding_passes_review_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            orig_ws = os.environ.get("FINDET_WORKSPACE")
            os.environ["FINDET_WORKSPACE"] = str(root)
            try:
                case_dir, _ = self._setup_case(
                    root,
                    rows_csv=(
                        "record_id,entity,period,actual_opex,budget_opex,currency,tax_basis\n"
                        "M-01,Acme India Pvt Ltd,2026-03,120000.00,100000.00,INR,net_of_tax\n"
                    ),
                )
                review = self._upsert_and_review(case_dir, {
                    "id": "F-01",
                    "title": "Opex variance exceeds budget by 20.00%",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "financial_impact": "20000.00",
                    "currency": "INR",
                    "summary": "March opex exceeded budget by INR 20,000.00 (20.00%).",
                    "citations": [{"file": "ledger.csv", "row": 2, "record_id": "M-01"}],
                    "alternative_explanations": ["Approved seasonal campaign spend."],
                    "evidence_verification": {
                        "entity": "Acme India Pvt Ltd",
                        "jurisdiction": "IN",
                        "period": "2026-03",
                        "currency": "INR",
                        "tax_basis": "net_of_tax",
                        "formula": {"op": "budget_variance_pct", "actual": "120000.00", "budget": "100000.00", "claimed_result": "20.00"},
                        "accounting_rule": {"kind": "budget_variance_pct", "jurisdiction": "IN"},
                        "checks": {"period": "pass", "source": "pass", "units": "pass", "accounting": "pass", "formula": "pass"},
                        "verdict": "verified",
                    },
                })
                self.assertTrue(review["passed"], review["errors"])
            finally:
                if orig_ws is None:
                    os.environ.pop("FINDET_WORKSPACE", None)
                else:
                    os.environ["FINDET_WORKSPACE"] = orig_ws

    def test_contradictions_caught_across_period_source_units_accounting_and_formula(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            orig_ws = os.environ.get("FINDET_WORKSPACE")
            os.environ["FINDET_WORKSPACE"] = str(root)
            try:
                case_dir, _ = self._setup_case(
                    root,
                    rows_csv=(
                        "record_id,entity,period,actual_opex,budget_opex,currency,tax_basis,record_type,amount\n"
                        "INV-APR,Acme US Inc,2026-04,120000.00,100000.00,USD,net_no_vat,credit_note,-5000.00\n"
                    ),
                )
                base_ev = {
                    "entity": "Acme India Pvt Ltd",      # units mismatch vs Acme US Inc
                    "jurisdiction": "US",
                    "period": "2026-03",                 # period mismatch vs 2026-04
                    "currency": "INR",                   # units mismatch vs USD
                    "tax_basis": "net_no_vat",
                    "formula": {"op": "budget_variance_pct", "actual": "999999.00", "budget": "100000.00", "claimed_result": "16.67"},
                    "accounting_rule": {"kind": "gst_rule37", "jurisdiction": "IN", "claimed_sign": "positive_charge"},
                    "checks": {"period": "pass", "source": "pass", "units": "pass", "accounting": "pass", "formula": "pass"},
                    "verdict": "verified",
                }
                review = self._upsert_and_review(case_dir, {
                    "id": "F-02",
                    "title": "Flawed multi-dimension claim",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "financial_impact": "5000.00",
                    "currency": "INR",
                    "summary": "Claim fails all five dimensions against actual row.",
                    "citations": [{"file": "ledger.csv", "row": 2, "record_id": "INV-APR"}],
                    "alternative_explanations": ["Credit note reversal."],
                    "evidence_verification": base_ev,
                })
                self.assertFalse(review["passed"])
                codes = {e["kind"] for e in review["errors"]}
                self.assertIn("evidence_verification_contradicted", codes)
                fv_err = next(e for e in review["errors"] if e["kind"] == "evidence_verification_contradicted")
                reasons = fv_err["reasons"]
                self.assertTrue(any(r.startswith("source:") for r in reasons))
                self.assertTrue(any(r.startswith("period:") for r in reasons))
                self.assertTrue(any(r.startswith("units:") for r in reasons))
                self.assertTrue(any(r.startswith("accounting:") for r in reasons))
                self.assertTrue(any(r.startswith("formula:") for r in reasons))
            finally:
                if orig_ws is None:
                    os.environ.pop("FINDET_WORKSPACE", None)
                else:
                    os.environ["FINDET_WORKSPACE"] = orig_ws

    def test_unknown_policy_forces_abstention_and_blocks_false_certainty(self) -> None:
        # Incompatible verdict on verified_discrepancy rejected at payload validation
        with self.assertRaises(CaseError):
            _validate_finding_payload({
                "id": "F-BAD",
                "title": "Blocked verified claim",
                "status": "verified_discrepancy",
                "evidence_confidence": "high",
                "financial_impact": "100.00",
                "currency": "USD",
                "summary": "Should fail payload check.",
                "citations": [{"file": "a.csv", "row": 2}],
                "alternative_explanations": ["None"],
                "evidence_verification": {
                    "checks": {"period": "pass", "source": "pass", "units": "pass", "accounting": "unknown", "formula": "not_applicable"},
                    "verdict": "insufficient_evidence",
                },
            })

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            orig_ws = os.environ.get("FINDET_WORKSPACE")
            os.environ["FINDET_WORKSPACE"] = str(root)
            try:
                case_dir, _ = self._setup_case(
                    root,
                    rows_csv="record_id,entity,period,amount,currency\nR-1,Acme UK Ltd,2026-03,2400.00,GBP\n",
                )
                # Claiming unexplained_anomaly when accounting policy is unverified must fail review gate
                review = self._upsert_and_review(case_dir, {
                    "id": "F-03",
                    "title": "Unverified UK capitalization policy",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "low",
                    "financial_impact": "2400.00",
                    "currency": "GBP",
                    "summary": "Requires capitalization policy verification.",
                    "citations": [{"file": "ledger.csv", "row": 2, "record_id": "R-1"}],
                    "alternative_explanations": ["Below company capitalization threshold."],
                    "evidence_verification": {
                        "entity": "Acme UK Ltd",
                        "jurisdiction": "UK",
                        "period": "2026-03",
                        "currency": "GBP",
                        "accounting_rule": {"kind": "capex_policy", "jurisdiction": "UK", "policy_verified": False},
                        "checks": {"period": "pass", "source": "pass", "units": "pass", "accounting": "pass", "formula": "not_applicable"},
                        "verdict": "verified",
                    },
                })
                self.assertFalse(review["passed"])
                self.assertIn("evidence_verification_abstain_required", {e["kind"] for e in review["errors"]})

                # Properly abstaining as insufficient_evidence passes review gate
                review_ok = self._upsert_and_review(case_dir, {
                    "id": "F-03",
                    "title": "Unverified UK capitalization policy",
                    "status": "insufficient_evidence",
                    "evidence_confidence": "low",
                    "financial_impact": None,
                    "currency": None,
                    "summary": "Requires capitalization policy verification.",
                    "citations": [{"file": "ledger.csv", "row": 2, "record_id": "R-1"}],
                    "alternative_explanations": ["Below company capitalization threshold."],
                    "missing_evidence": ["Company capitalization policy document."],
                    "evidence_verification": {
                        "entity": "Acme UK Ltd",
                        "jurisdiction": "UK",
                        "period": "2026-03",
                        "currency": "GBP",
                        "accounting_rule": {"kind": "capex_policy", "jurisdiction": "UK", "policy_verified": False},
                        "checks": {"period": "pass", "source": "pass", "units": "pass", "accounting": "unknown", "formula": "not_applicable"},
                        "verdict": "insufficient_evidence",
                    },
                })
                self.assertTrue(review_ok["passed"], review_ok["errors"])
            finally:
                if orig_ws is None:
                    os.environ.pop("FINDET_WORKSPACE", None)
                else:
                    os.environ["FINDET_WORKSPACE"] = orig_ws


if __name__ == "__main__":
    unittest.main()
