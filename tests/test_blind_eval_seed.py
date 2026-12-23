"""Regression tests for eval seed variation, grader honesty, and reproducibility.

Covers:
- claims-01: same seed => byte-identical output; different seeds => different data with valid oracles
- claims-02: confirmed amounts for unverifiable schemes must be flagged by the grader
- claims-05: _run_deterministic_check_twice must use identical args for both subprocess calls
- claims-06: detection_recall and amount_correct_recall must be reported separately;
             a wrong amount must fail the run and be visible in the headline
"""
from __future__ import annotations

import csv
import importlib
import inspect
import json
import re
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "eval"), str(ROOT / "scripts")]

import generate_synthetic_cases as _gsc  # noqa: F401
import run_blind_eval as _rbe
from generate_synthetic_cases import generate_all


# ---------------------------------------------------------------------------
# Shared helper: mock return value for review_case_deliverables
# ---------------------------------------------------------------------------

_PASS_REVIEW = {"passed": True, "errors": [], "warnings": []}


# ---------------------------------------------------------------------------
# claims-01: seed variation
# ---------------------------------------------------------------------------

class TestSeedVariation(unittest.TestCase):
    """Different seeds must produce different data; same seed must be byte-identical."""

    def setUp(self) -> None:
        self._ctx = tempfile.TemporaryDirectory()
        self._tmp = Path(self._ctx.name)

    def tearDown(self) -> None:
        self._ctx.cleanup()

    def _ev(self, seed: int) -> Path:
        out = self._tmp / f"s{seed}"
        generate_all(out, seed=seed)
        return out / "case_complete_p2p" / "blind_evidence"

    def test_same_seed_byte_identical(self) -> None:
        """Running generate_all twice with the same seed must produce byte-identical files."""
        a = self._tmp / "a"
        b = self._tmp / "b"
        generate_all(a, seed=20261123)
        generate_all(b, seed=20261123)
        for fname in ("invoices.csv", "payments.csv", "purchase_orders.csv"):
            fa = (a / "case_complete_p2p" / "blind_evidence" / fname).read_text()
            fb = (b / "case_complete_p2p" / "blind_evidence" / fname).read_text()
            self.assertEqual(fa, fb, f"{fname} not byte-identical for the same seed")

    def test_different_seeds_different_invoices(self) -> None:
        """Different seeds must produce different invoices.csv content."""
        fa = (self._ev(20261123) / "invoices.csv").read_text()
        fb = (self._ev(99999) / "invoices.csv").read_text()
        self.assertNotEqual(
            fa, fb,
            "invoices.csv is identical for different seeds — rng is not being used to vary the data",
        )

    def test_different_seeds_different_payments(self) -> None:
        """Different seeds must produce different payments.csv content."""
        fa = (self._ev(20261123) / "payments.csv").read_text()
        fb = (self._ev(12345) / "payments.csv").read_text()
        self.assertNotEqual(
            fa, fb,
            "payments.csv is identical for different seeds — rng is not being used",
        )

    def test_oracle_scheme01_impact_matches_generated_payment(self) -> None:
        """SCHEME-01 expected_impact must equal the generated duplicate-payment amount, not be hardcoded."""
        for seed in (20261123, 77777):
            with self.subTest(seed=seed):
                out = self._tmp / f"oi_{seed}"
                generate_all(out, seed=seed)
                key = json.loads(
                    (out / "case_complete_p2p" / "sealed_answer_key" / "answer_key.json").read_text()
                )
                s1 = next(s for s in key["verifiable_schemes"] if s["id"] == "SCHEME-01")
                payments = list(csv.DictReader(
                    (out / "case_complete_p2p" / "blind_evidence" / "payments.csv").open()
                ))
                pay_ids = [i for i in s1["expected_record_ids"] if str(i).startswith("PAY-")]
                pay_amounts = [Decimal(p["amount"]) for p in payments if p["payment_id"] in pay_ids]
                self.assertGreaterEqual(len(pay_amounts), 2, f"SCHEME-01 must have >=2 PAY ids in oracle (seed={seed})")
                self.assertEqual(pay_amounts[0], pay_amounts[1], "Duplicate payments must have equal amounts")
                self.assertEqual(
                    Decimal(s1["expected_impact"]), pay_amounts[0],
                    f"Oracle expected_impact {s1['expected_impact']} != payment amount {pay_amounts[0]} for seed={seed}",
                )

    def test_oracle_scheme05_impact_derived_from_rate_diff(self) -> None:
        """SCHEME-05 expected_impact must equal (billed_rate - po_rate) * qty from generated rows."""
        for seed in (20261123, 55555):
            with self.subTest(seed=seed):
                out = self._tmp / f"s5_{seed}"
                generate_all(out, seed=seed)
                key = json.loads(
                    (out / "case_complete_p2p" / "sealed_answer_key" / "answer_key.json").read_text()
                )
                s5 = next(s for s in key["verifiable_schemes"] if s["id"] == "SCHEME-05")
                inv_lines = list(csv.DictReader(
                    (out / "case_complete_p2p" / "blind_evidence" / "invoice_lines.csv").open()
                ))
                po_lines = list(csv.DictReader(
                    (out / "case_complete_p2p" / "blind_evidence" / "po_lines.csv").open()
                ))
                inv_id = next((i for i in s5["expected_record_ids"] if str(i).startswith("INV-")), None)
                po_id = next((i for i in s5["expected_record_ids"] if str(i).startswith("PO-")), None)
                self.assertIsNotNone(inv_id, "SCHEME-05 oracle must reference an INV- id")
                self.assertIsNotNone(po_id, "SCHEME-05 oracle must reference a PO- id")
                il = next((r for r in inv_lines if r["invoice_id"] == inv_id), None)
                pl = next((r for r in po_lines if r["po_id"] == po_id), None)
                self.assertIsNotNone(il, f"invoice_line for {inv_id} not found")
                self.assertIsNotNone(pl, f"po_line for {po_id} not found")
                assert il is not None and pl is not None
                overbill = (Decimal(il["unit_price"]) - Decimal(pl["unit_price"])) * Decimal(il["qty"])
                self.assertEqual(
                    Decimal(s5["expected_impact"]), overbill,
                    f"Oracle SCHEME-05 impact {s5['expected_impact']} != computed {overbill} for seed={seed}",
                )

    def test_oracle_forbidden_ids_present_in_generated_data(self) -> None:
        """Every forbidden_id in innocent_lookalikes must appear in the generated CSV data."""
        for seed in (20261123, 42):
            with self.subTest(seed=seed):
                out = self._tmp / f"fi_{seed}"
                generate_all(out, seed=seed)
                key = json.loads(
                    (out / "case_complete_p2p" / "sealed_answer_key" / "answer_key.json").read_text()
                )
                all_text = "".join(
                    f.read_text()
                    for f in (out / "case_complete_p2p" / "blind_evidence").glob("*.csv")
                )
                for lk in key.get("innocent_lookalikes", []):
                    for fid in lk["forbidden_ids"]:
                        self.assertIn(
                            fid, all_text,
                            f"Lookalike forbidden ID {fid!r} missing from generated data (seed={seed})",
                        )

    def test_different_seeds_cover_all_seven_cases(self) -> None:
        """generate_all must produce all seven case directories for every seed."""
        expected_cases = [
            "case_complete_p2p", "case_incomplete_evidence", "case_revenue_leakage",
            "case_india_smb_monthly", "case_messy_indian_pilot", "case_forensic_fraud_suite",
            "case_v16_controller_suite",
        ]
        for seed in (20261123, 11111):
            with self.subTest(seed=seed):
                out = self._tmp / f"seven_{seed}"
                summary = generate_all(out, seed=seed)
                self.assertEqual(
                    summary["cases"], expected_cases,
                    f"generate_all must return all 7 cases for seed={seed}",
                )
                for case in expected_cases:
                    ak = out / case / "sealed_answer_key" / "answer_key.json"
                    self.assertTrue(ak.exists(), f"{case}/answer_key.json missing for seed={seed}")


# ---------------------------------------------------------------------------
# claims-02: unverifiable schemes must be flagged when confirmed amounts are claimed
# ---------------------------------------------------------------------------

class TestUnverifiableSchemeGrading(unittest.TestCase):
    """Claiming confirmed amounts for unverifiable schemes must surface as a grading failure."""

    def setUp(self) -> None:
        self._ctx = tempfile.TemporaryDirectory()
        self._tmp = Path(self._ctx.name)

    def tearDown(self) -> None:
        self._ctx.cleanup()

    def test_incomplete_case_key_has_unverifiable_section(self) -> None:
        """The incomplete case answer key must have an unverifiable_without_missing_records list."""
        generate_all(self._tmp / "data", seed=20261123)
        key = json.loads(
            (self._tmp / "data" / "case_incomplete_evidence" / "sealed_answer_key" / "answer_key.json").read_text()
        )
        unv = key.get("unverifiable_without_missing_records", [])
        self.assertGreater(len(unv), 0, "Incomplete case must list unverifiable schemes")
        for item in unv:
            self.assertIn("id", item)
            self.assertIn("kind", item)
            self.assertIn("reason", item)

    def test_grade_case_flags_unverifiable_confirmed_impact(self) -> None:
        """_grade_case must add unverifiable_confirmed_impacts when an agent claims a confirmed
        financial_impact for a scheme that cannot be graded due to missing records."""
        generate_all(self._tmp / "data", seed=20261123)
        ev_dir = self._tmp / "data" / "case_incomplete_evidence" / "blind_evidence"
        key = json.loads(
            (self._tmp / "data" / "case_incomplete_evidence" / "sealed_answer_key" / "answer_key.json").read_text()
        )
        unv = key.get("unverifiable_without_missing_records", [])
        self.assertTrue(unv, "Need at least one unverifiable scheme to test")
        first_unv = unv[0]

        # Build a minimal case_dir with a finding that claims confirmed impact for the unverifiable scheme
        case_dir = self._tmp / "fake_case"
        case_dir.mkdir()
        (case_dir / "working").mkdir()
        (case_dir / "reports").mkdir()
        # Fabricate a finding claiming confirmed impact for an unverifiable scheme
        fake_findings = {
            "findings": [
                {
                    "id": "F-BAD-01",
                    "status": "confirmed",
                    "check_kind": first_unv["kind"],
                    "financial_impact": "14850.00",
                    "currency": "USD",
                    "citations": [],
                    "summary": "Fabricated confirmed claim for a scheme that cannot be verified",
                }
            ]
        }
        (case_dir / "findings.json").write_text(json.dumps(fake_findings))
        report_path = case_dir / "reports" / "report.md"
        report_path.write_text(
            "# Incomplete Evidence Review\n"
            "Period: 2026-01-01..2026-06-30\n"
            "Missing months: 2026-05, 2026-06\n"
        )
        exec_meta = {
            "reproducible_100pct": True,
            "evidence_read_only_intact": True,
            "resumed_integrity_ok": True,
            "interruptions_before_checkpoint": 0,
            "report_path": str(report_path),
        }
        # Mock review_case_deliverables: we test _grade_case's own unverifiable-scheme check,
        # not the report reviewer, so bypass the case-initialization requirements.
        with patch("run_blind_eval.review_case_deliverables", return_value=_PASS_REVIEW):
            result = _rbe._grade_case(case_dir, ev_dir, key, exec_meta)
        self.assertIn(
            "unverifiable_confirmed_impacts", result,
            "_grade_case must return unverifiable_confirmed_impacts key",
        )
        self.assertTrue(
            result["unverifiable_confirmed_impacts"],
            "unverifiable_confirmed_impacts must be non-empty when a confirmed impact is claimed "
            f"for scheme kind={first_unv['kind']!r} (which needs missing records); got result={result}",
        )


# ---------------------------------------------------------------------------
# claims-05: _run_deterministic_check_twice must use identical args for both subprocess calls
# ---------------------------------------------------------------------------

class TestDeterministicCheckTwice(unittest.TestCase):
    """Both subprocess calls in _run_deterministic_check_twice must use identical arguments."""

    def test_both_runs_use_same_args(self) -> None:
        """The two _run_py(SCRIPTS_DIR/verify_checks.py, ...).stdout calls must be identical.

        The fix passes a shared args tuple (e.g. full_args) to both calls, making the two
        substrings that call _run_py identical. We detect the original bug (second call had extra
        flags) by checking that there are either 0 or 2 occurrences of _run_py(...).stdout and
        that they are identical strings.
        """
        src = inspect.getsource(_rbe._run_deterministic_check_twice)
        # Collect both _run_py(...).stdout call expressions.
        # They may span multiple lines, but each ends with ).stdout or ).stdout (stripped).
        calls = re.findall(r'_run_py\([^)]+\)\.stdout', src, re.DOTALL)
        self.assertEqual(len(calls), 2, f"Expected exactly 2 _run_py(...).stdout calls, got {calls!r}")
        self.assertEqual(
            calls[0].strip(), calls[1].strip(),
            f"Both _run_py calls must have identical arguments:\n  call1={calls[0]!r}\n  call2={calls[1]!r}",
        )

    def test_no_extra_out_flag_in_one_run(self) -> None:
        """The '--out' flag must not appear asymmetrically (once in second call, missing in first).

        After the fix, '--out' appears in a shared args tuple that both calls use — both see it
        or neither does.  The bug pattern was n_out_in_second == 1 AND n_out_in_first == 0.
        """
        src = inspect.getsource(_rbe._run_deterministic_check_twice)
        # Split around the two _run_py calls and check symmetry.
        # Easier: verify the two .stdout calls are identical (covered by test_both_runs_use_same_args),
        # and additionally confirm '--out' is present (the check is for the case where it was dropped).
        self.assertIn(
            '"--out"', src,
            "_run_deterministic_check_twice must pass '--out' to write the output file",
        )


# ---------------------------------------------------------------------------
# claims-06: detection_recall and amount_correct_recall reported separately
# ---------------------------------------------------------------------------

class TestRecallReporting(unittest.TestCase):
    """_grade_case must report detection_recall and amount_correct_recall as separate fields."""

    def setUp(self) -> None:
        self._ctx = tempfile.TemporaryDirectory()
        self._tmp = Path(self._ctx.name)
        generate_all(self._tmp / "data", seed=20261123)
        self._ev_dir = self._tmp / "data" / "case_complete_p2p" / "blind_evidence"
        self._key = json.loads(
            (self._tmp / "data" / "case_complete_p2p" / "sealed_answer_key" / "answer_key.json").read_text()
        )

    def tearDown(self) -> None:
        self._ctx.cleanup()

    def _build_case(self, wrong_amount_scheme: str | None = None) -> Path:
        """Create a minimal valid case directory for grading."""
        case_dir = self._tmp / f"case_{wrong_amount_scheme or 'ok'}"
        case_dir.mkdir(exist_ok=True)
        (case_dir / "working").mkdir(exist_ok=True)
        (case_dir / "reports").mkdir(exist_ok=True)
        findings_list = []
        for sch in self._key["verifiable_schemes"]:
            if sch.get("expected_status") == "insufficient_evidence":
                status, impact, currency = "insufficient_evidence", None, None
            else:
                status = "confirmed"
                impact = sch.get("expected_impact")
                currency = self._key.get("expected_currency", "USD")
                if wrong_amount_scheme and sch["id"] == wrong_amount_scheme:
                    impact = "9999999.00"  # Intentionally wrong amount
            # _finding_matches_ids searches the entire JSON blob, so embedding the
            # expected_record_ids in the citations is enough for the scheme to be detected.
            # Use the aliased kind so _kind_aligned passes (e.g. "exact_duplicate_payment"
            # maps to "exact_duplicate_invoice_or_payment").
            aliased_kind = next(iter(_rbe._SCHEME_KIND_ALIASES.get(sch["kind"], {sch["kind"]})))
            findings_list.append({
                "id": f"F-{sch['id']}",
                "status": status,
                "check_kind": aliased_kind,
                "financial_impact": impact,
                "currency": currency,
                "citations": [
                    {"file": "invoices.csv", "row": 1, "record_id": rid}
                    for rid in sch["expected_record_ids"][:1]
                ],
                "summary": f"Test finding for {sch['id']}",
            })
        (case_dir / "findings.json").write_text(json.dumps({"findings": findings_list}))
        # Provide a *_match.json file for any scheme that uses the recorded_payment grading
        # path (expected_recorded_payment is not None).  Without this file the grader has
        # no payment_receipts rows and always flags those schemes as recorded_payment_mismatches,
        # even when the finding is correct.
        currency = self._key.get("expected_currency", "USD")
        receipt_rows = []
        for sch in self._key["verifiable_schemes"]:
            if sch.get("expected_recorded_payment") is not None:
                for pid in sch["expected_record_ids"]:
                    receipt_rows.append({
                        "kind": "unmatched_payment",
                        "payment_id": pid,
                        "currency": currency,
                        "payment_amount": sch["expected_recorded_payment"],
                    })
        if receipt_rows:
            (case_dir / "working" / "payments_match.json").write_text(
                json.dumps({"findings": receipt_rows})
            )
        report_path = case_dir / "reports" / "report.md"
        report_path.write_text("# Test Report\nPeriod: 2026-01-01..2026-06-30\n")
        return case_dir

    def _grade(self, wrong_amount_scheme: str | None = None) -> dict[str, Any]:
        case_dir = self._build_case(wrong_amount_scheme)
        exec_meta = {
            "reproducible_100pct": True, "evidence_read_only_intact": True,
            "resumed_integrity_ok": True, "interruptions_before_checkpoint": 0,
            "report_path": str(case_dir / "reports" / "report.md"),
        }
        # Mock review_case_deliverables: we test _grade_case's own recall/amount logic,
        # not the report reviewer, so bypass the case-initialization requirements.
        with patch("run_blind_eval.review_case_deliverables", return_value=_PASS_REVIEW):
            result: dict[str, Any] = _rbe._grade_case(case_dir, self._ev_dir, self._key, exec_meta)
            return result

    def test_detection_recall_key_present(self) -> None:
        """_grade_case must return a detection_recall key."""
        result = self._grade()
        self.assertIn("detection_recall", result, "detection_recall missing from _grade_case output")

    def test_amount_correct_recall_key_present(self) -> None:
        """_grade_case must return an amount_correct_recall key."""
        result = self._grade()
        self.assertIn("amount_correct_recall", result, "amount_correct_recall missing from _grade_case output")

    def test_correct_amounts_give_full_recall(self) -> None:
        """When all amounts are correct, detection_recall and amount_correct_recall must both be 1.0."""
        result = self._grade()
        self.assertAlmostEqual(result["detection_recall"], 1.0, places=4)
        self.assertAlmostEqual(result["amount_correct_recall"], 1.0, places=4)

    def test_wrong_amount_reduces_amount_correct_recall(self) -> None:
        """When one scheme has a wrong amount, amount_correct_recall must be < detection_recall."""
        result = self._grade(wrong_amount_scheme="SCHEME-01")
        self.assertLess(
            result["amount_correct_recall"], result["detection_recall"],
            "amount_correct_recall must be less than detection_recall when an amount is wrong",
        )

    def test_wrong_amount_causes_impact_mismatch(self) -> None:
        """Wrong amount must produce a non-empty impact_mismatches list (triggers run failure)."""
        result = self._grade(wrong_amount_scheme="SCHEME-01")
        self.assertTrue(
            result["impact_mismatches"],
            "impact_mismatches must be non-empty when a wrong amount is claimed",
        )


# ---------------------------------------------------------------------------
# claims-03: grade_business_months.main() must exit nonzero on failures
# ---------------------------------------------------------------------------

class TestGradeBusinessMonthsExitCode(unittest.TestCase):
    """grade_business_months.main() must return 1 when any firm has failures.

    This tests the fix for the 'wrong result scores as a pass' path: the previous
    __main__ block printed results but always exited 0, so a CI gate relying on
    the exit code would not detect grading failures.
    """

    def test_main_function_exists(self) -> None:
        """grade_business_months must expose a main() callable that returns int."""
        gbm = importlib.import_module("eval.grade_business_months")
        self.assertTrue(callable(getattr(gbm, "main", None)), "grade_business_months.main() must exist")

    def test_main_returns_int(self) -> None:
        """main() return value must be an int (suitable for SystemExit)."""
        gbm = importlib.import_module("eval.grade_business_months")
        sig = inspect.signature(gbm.main)
        ann = sig.return_annotation
        # Accept int or no annotation (backward compat), but reject known-wrong types.
        self.assertNotIn(ann, (str, float, bool, None, type(None)),
                         "main() return annotation must be int or absent, got {ann!r}")

    def test_any_failure_exits_nonzero(self) -> None:
        """main() itself must fail when any company has a failed attempt, gap or changed original."""
        gbm = importlib.import_module("eval.grade_business_months")
        clean: dict[str, Any] = {"failed_attempts": 0, "missing_checked_months": [], "missing_requested_files": [], "changed_originals": []}
        cases: list[tuple[dict[str, Any], int]] = [({}, 0), ({"failed_attempts": 1}, 1), ({"missing_checked_months": ["jan.csv"]}, 1),
                 ({"missing_requested_files": ["jan.csv"]}, 1), ({"changed_originals": ["jan.csv"]}, 1)]
        for change, expected in cases:
            with (self.subTest(change=change), patch.object(gbm, "audit", return_value={"ok": clean, "other": clean | change}),
                  patch.object(sys, "argv", ["grade_business_months.py", ".", "1"]), patch("builtins.print")):
                self.assertEqual(gbm.main(), expected)


# ---------------------------------------------------------------------------
# claims-04: Multiple seeds produce valid, distinct oracles
# ---------------------------------------------------------------------------

class TestMultiSeedOracles(unittest.TestCase):
    """Generate cases with 5 different seeds and verify each oracle is self-consistent.

    claims-04 requires running at least 5 seeds and reporting recall/precision
    for each.  The grader needs a live FinDet investigation run to produce
    findings; that round-trip is outside this unit-test scope.  What we can and
    must check here is that the oracle itself is structurally valid and differs
    between seeds, so that any investigation result can be graded honestly.

    Real recall/precision numbers for each seed are obtained by running:
        py -m eval.run_blind_eval --seed <N>
    and are recorded in docs/EVALUATION-RESULTS.md.
    """

    SEEDS = [20261123, 42, 12345, 99999, 55555]

    def _load_oracle(self, seed: int) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "data"
            summary = generate_all(out, seed=seed)
            key_path = out / "case_complete_p2p" / "sealed_answer_key" / "answer_key.json"
            key = json.loads(key_path.read_text())
            return {"summary": summary, "key": key, "seed": seed}

    def test_all_seeds_produce_valid_oracles(self) -> None:
        """Every seed must produce an oracle with verifiable schemes, each having expected_record_ids."""
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                data = self._load_oracle(seed)
                key = data["key"]
                self.assertIn("verifiable_schemes", key, f"seed={seed}: missing verifiable_schemes")
                for sch in key["verifiable_schemes"]:
                    self.assertTrue(sch.get("expected_record_ids"),
                                    f"seed={seed}: scheme {sch['id']} missing expected_record_ids")

    def test_different_seeds_produce_different_oracles(self) -> None:
        """Any two distinct seeds must produce at least one differing expected impact or record ID."""
        oracles = {}
        for seed in self.SEEDS:
            data = self._load_oracle(seed)
            # Fingerprint: sorted list of (scheme_id, expected_impact, first_record_id) tuples
            fingerprint = tuple(sorted(
                (sch["id"], sch.get("expected_impact"), sch["expected_record_ids"][0])
                for sch in data["key"]["verifiable_schemes"]
            ))
            oracles[seed] = fingerprint
        unique = set(oracles.values())
        self.assertEqual(
            len(unique), len(self.SEEDS),
            f"All {len(self.SEEDS)} seeds must produce distinct oracles; "
            f"got only {len(unique)} distinct fingerprints",
        )

    def test_oracle_amounts_are_computable_from_seed(self) -> None:
        """Same seed twice must produce byte-identical oracle amounts (deterministic)."""
        for seed in self.SEEDS[:2]:  # 2 seeds is enough to prove the invariant
            with self.subTest(seed=seed):
                d1 = self._load_oracle(seed)
                d2 = self._load_oracle(seed)
                amounts1 = [(s["id"], s.get("expected_impact")) for s in d1["key"]["verifiable_schemes"]]
                amounts2 = [(s["id"], s.get("expected_impact")) for s in d2["key"]["verifiable_schemes"]]
                self.assertEqual(amounts1, amounts2, f"seed={seed}: oracle amounts not deterministic")

    def test_seven_cases_generated_per_seed(self) -> None:
        """Every seed must generate all 7 cases."""
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                data = self._load_oracle(seed)
                n = len(data["summary"]["cases"])
                self.assertEqual(
                    n, 7,
                    f"seed={seed}: expected 7 cases, got {n}: {data['summary']['cases']}",
                )


if __name__ == "__main__":
    unittest.main()
