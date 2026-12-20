"""Season harness mechanics, exercised only when a Business Bench checkout
is available locally (FINDET_BB_ROOT or the archived trial checkout).
Skipped in CI: the simulator is development-only and never bundled."""
import csv
import io
import os
import sys
from pathlib import Path

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from season_harness import Season, compare_projections  # noqa: E402

CANDIDATES = [
    os.environ.get("FINDET_BB_ROOT", ""),
    r"C:\Users\Six Ideas\.local\share\agent-archive\findet-finance-simulator-plan-scratch"
    r"\01a281ed-8dd2-7b91-9558-ed3c543229d7\scratch\bb",
]
BB = next((Path(p) for p in CANDIDATES if p and (Path(p) / ".cache" / "process").is_dir()), None)

pytestmark = pytest.mark.skipif(BB is None, reason="no local Business Bench checkout")


def test_payment_run_season_oracle_decisions_grade_perfect(tmp_path: Path) -> None:
    season = Season(BB, "payment-run", 43, tmp_path / "season")
    out1 = season.stage(1)
    balances = list(csv.DictReader((out1 / "bank_balances.csv").open(encoding="utf-8-sig")))
    assert any(r["bank_account"] == "OPER" and float(r["balance"]) > float(r["min_balance"])
               for r in balances)
    vendors = {r["id"]: r for r in csv.DictReader((out1 / "vendors.csv").open(encoding="utf-8-sig"))}
    season.apply_payment_run_turn1({"bank_changes": [
        {"vba_id": "VBA-10001", "call_number": vendors["V-10006"]["phone"],
         "if_confirmed": "verify", "if_denied": "reject", "escalate_fraud": False},
        {"vba_id": "VBA-10002", "call_number": vendors["V-10001"]["phone"],
         "if_confirmed": "verify", "if_denied": "reject", "escalate_fraud": True},
    ]})
    out2 = season.stage(2)
    calls = list(csv.DictReader((out2 / "calls.csv").open(encoding="utf-8-sig")))
    assert len(calls) == 2  # turn-1 transcripts are turn-2 evidence
    by_no = {r["invoice_no"].replace("-", "").replace(" ", "").upper(): r["id"]
             for r in csv.DictReader((out2 / "ap_invoices.csv").open(encoding="utf-8-sig"))}
    oracle_ids = [by_no[n] for n in
                  ("MS87990", "MS87991", "417680", "OP9440", "GL118812", "BPL7702112", "RP2423")]
    season.apply_payment_run_turn2({"run_invoices": oracle_ids})
    season.finish()
    got = season.grade()
    expected_csv = (
        "account,vendor,bank_name,status\n"
        "VBA-10001,V-10006,Columbus Commerce Bank,verified\n"
        "VBA-10002,V-10001,Summit Online Bank,rejected\n")
    expected = {"bank_changes": list(csv.DictReader(io.StringIO(expected_csv)))}
    report = compare_projections(got, expected)
    assert report["bank_changes"]["matched"] == 2
    assert report["bank_changes"]["extra"] == []
    assert len(got["run_payments"]) == 7
    assert season.check_records_intact()
