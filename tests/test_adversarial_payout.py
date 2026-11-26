from __future__ import annotations

import csv
import json
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

try:
    import pytest
except ModuleNotFoundError as exc:
    if exc.name != "pytest":
        raise
    raise unittest.SkipTest("The adversarial payout tests use pytest fixtures.") from exc

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _write(path: Path, *rows: dict[str, str]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=sorted({key for row in rows for key in row}))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _run(script: str, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / script), *map(str, args)], capture_output=True, encoding="utf-8")


def _json(script: str, *args: str | Path) -> dict[str, Any]:
    result = _run(script, *args)
    assert result.returncode == 0, result.stderr or result.stdout
    return json.loads(result.stdout)


def _case(tmp_path: Path) -> Path:
    case = tmp_path / "case"
    _json("case_manager.py", "init", "--case-dir", case, "--case-id", "payout", "--title", "Vendor payout",
          "--concern", "Beneficiary mismatch", "--period", "2026-04", "--business", "Synthetic",
          "--objective", "Test alternative explanations", "--authorized-root", tmp_path)
    return case


def _register(case: Path, path: Path, independence: str, *options: str) -> dict[str, Any]:
    return _json("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", "Synthetic source",
                 "--period", "2026-04", "--independence", independence, *options)


PAYMENT = {"payment_id": "P1", "vendor_id": "V1", "beneficiary_account": "200001", "date": "2026-04-10", "amount": "50000", "currency": "INR"}
MASTER = {"vendor_id": "V1", "vendor_name": "Test Vendor", "bank_account": "100001", "as_of_date": "2026-04-01", "status": "active"}
CHANGE = {"change_id": "C1", "vendor_id": "V1", "field": "bank_account", "old_value": "100001", "new_value": "200001",
          "change_date": "2026-04-05", "approval_date": "2026-04-06", "changed_by": "maker", "approved_by": "checker", "approval_status": "approved"}


def test_earlier_payout_is_not_cleared_by_a_rejected_or_later_approval(tmp_path: Path) -> None:
    payments = _write(tmp_path / "payments.csv", PAYMENT)
    vendors = _write(tmp_path / "vendors.csv", MASTER)
    changes = tmp_path / "changes.csv"
    for variant in ({**CHANGE, "approval_status": "rejected"}, {**CHANGE, "approval_date": "2026-04-11"}):
        _write(changes, variant)
        result = _json("verify_checks.py", "vendors", "--vendors", vendors, "--payments", payments, "--vendor-changes", changes)
        assert [f["kind"] for f in result["findings"]] == ["beneficiary_account_mismatch"]
        assert not result["lookalikes_filtered"]


def test_reregistering_changed_evidence_keeps_the_original_hash(tmp_path: Path) -> None:
    case = _case(tmp_path)
    path = _write(tmp_path / "payments.csv", PAYMENT)
    registered = _register(case, path, "independent_financial")
    _write(path, {**PAYMENT, "amount": "1"})
    result = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", "Bank",
                  "--period", "2026-04", "--independence", "independent_financial")
    assert result.returncode != 0
    manifest = json.loads((case / "evidence-manifest.json").read_text(encoding="utf-8"))
    assert manifest["evidence"][0]["sha256"] == registered["sha256"]


def _start(
    case: Path, tmp_path: Path, *, incorrect_locators: bool = False, payment: dict[str, str] | None = None,
) -> tuple[str | Path, ...]:
    row = dict(payment if payment is not None else PAYMENT)
    if incorrect_locators:
        row.update(source_file="other.csv", source_row="9999")
    bank = _write(tmp_path / "bank.csv", row)
    master = _write(tmp_path / "vendor_master.csv", MASTER)
    _register(case, bank, "independent_financial", "--role", "vendor_payment")
    _register(case, master, "internal_accounting", "--role", "vendor_master_baseline")
    return ("reassess-payout", "--case-dir", case, "--payment-id", "P1")


def test_interrupted_payout_reassessment_blocks_review_until_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = _case(tmp_path)
    args = _start(case, tmp_path)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import case_manager

    append = case_manager._append_jsonl

    def interrupt(path: Path, record: dict[str, Any]) -> None:
        if record.get("action") == "verify_payout_reassessment":
            raise KeyboardInterrupt
        append(path, record)

    with monkeypatch.context() as patch:
        patch.setattr(case_manager, "_append_jsonl", interrupt)
        with pytest.raises(KeyboardInterrupt):
            case_manager.main(list(map(str, args)))
    assert len(list((case / "working").glob("payout-*.json"))) == 1
    assert json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"] == []
    gaps = _json("case_manager.py", "check-gaps", "--case-dir", case, "--json")
    assert any(g["kind"] == "payout_reassessment_incomplete" for g in gaps["gaps"])
    report_args = ("report", "--case-dir", case)
    review_args = ("--case-dir", case, "--allow-open-tasks", "--markdown-only")
    _json("case_manager.py", *report_args)
    review = _run("review_report.py", *review_args)
    assert review.returncode == 1 and "payout_reassessment_incomplete" in review.stdout

    retry = _json("case_manager.py", *args)
    assert retry["active_finding_id"]
    assert len(json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]) == 1
    assert _json("case_manager.py", "check-gaps", "--case-dir", case, "--json")["ready_for_checkpoint"]
    _json("case_manager.py", *report_args)
    assert _json("review_report.py", *review_args)["passed"]

    _json("case_manager.py", "feedback", "--case-dir", case, "--finding-id", retry["active_finding_id"],
          "--outcome", "dismissed", "--explanation", "Initial mismatch was expected.",
          "--verification-basis", "Reviewed initial case records")
    changes = _write(tmp_path / "self_approved.csv", {**CHANGE, "approved_by": "maker"})
    _register(case, changes, "internal_accounting", "--role", "vendor_bank_change_log")

    def interrupt_finding(*_args: Any, **_kwargs: Any) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(case_manager, "upsert_finding_record", interrupt_finding)
        with pytest.raises(KeyboardInterrupt):
            case_manager.main(list(map(str, args)))
    _json("case_manager.py", *report_args)
    assert "payout_reassessment_incomplete" in _run("review_report.py", *review_args).stdout
    changed = _json("case_manager.py", *args)
    assert changed["active_finding_id"] == retry["active_finding_id"]
    current = json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]
    assert len(current) == 1 and current[0]["check_kind"] == "payout_bank_change_same_actor"
    assert current[0].get("feedback_outcome") is None
    _json("case_manager.py", *report_args)
    assert _json("review_report.py", *review_args)["passed"]


def test_case_changes_its_explanation_and_blocks_stale_reports(tmp_path: Path) -> None:
    case = _case(tmp_path)
    args = _start(case, tmp_path, incorrect_locators=True, payment={**PAYMENT, "currency": "KWD", "amount": "0.001"})
    initial = _json("case_manager.py", *args)
    pending = initial["assessment"]
    assert pending["state"] == "awaiting_change_log"
    assert pending["alternative_status"] == "untested"
    assert pending["citations"][0]["file"] == str(tmp_path / "bank.csv")
    assert pending["citations"][0]["row"] == 2

    report_args = ("report", "--case-dir", case, "--xlsx")
    _json("case_manager.py", *report_args)
    flags = ("--case-dir", case, "--strict-evidence")
    assert _json("review_report.py", *flags)["passed"]

    partial = _write(tmp_path / "partial.csv", {**CHANGE, "change_id": "UNVERIFIED"})
    _register(case, partial, "unverified", "--role", "vendor_bank_change_log")
    assert _json("case_manager.py", *args)["assessment"]["state"] == "awaiting_change_log"
    change_log = _write(tmp_path / "change_log.csv", CHANGE)
    _register(case, change_log, "internal_accounting", "--role", "vendor_bank_change_log")
    stale = _run("review_report.py", *flags)
    assert "stale_payout_assessment" in stale.stdout

    cleared = _json("case_manager.py", *args)
    assert cleared["active_finding_id"] is None
    assert cleared["assessment"]["hypothesis_id"] == pending["hypothesis_id"]
    assert (cleared["assessment"]["hypothesis_status"], cleared["assessment"]["alternative_status"]) == ("refuted", "supported")
    _json("case_manager.py", *report_args)
    assert _json("review_report.py", *flags)["passed"]

    # A late-arriving export contains a change effective before payment and after C1.
    supplement = _write(tmp_path / "supplement.csv",
                        {**CHANGE, "change_id": "C2", "old_value": "200001", "new_value": "300001", "change_date": "2026-04-08", "approval_date": "2026-04-09"},
                        {**CHANGE, "change_id": "C3", "vendor_id": "V2"})
    _register(case, supplement, "internal_accounting", "--role", "vendor_bank_change_log")
    reopened = _json("case_manager.py", *args)
    assert reopened["active_finding_id"] == initial["active_finding_id"]
    assert reopened["assessment"]["state"] == "account_mismatch"
    assert reopened["assessment"]["alternative_status"] == "refuted"
    assert reopened["assessment"]["amount"] == "0.001"
    assert "KWD 0.001" in reopened["assessment"]["summary"]
    assert not any(citation.get("record_id") == "C3" for citation in reopened["assessment"]["citations"])
    assert "payout_report_drift" in _run("review_report.py", *flags).stdout
    _json("case_manager.py", *report_args)
    assert _json("review_report.py", *flags)["passed"]

    artifact = Path(reopened["out_file"])
    artifact.write_text(artifact.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert "unverified_payout_assessment" in _run("review_report.py", *flags).stdout


def test_new_payout_explanation_retires_exact_legacy_lead_and_blocks_replay(tmp_path: Path) -> None:
    case = _case(tmp_path)
    args = _start(case, tmp_path)
    output = case / "working" / "old-vendors.json"
    _json("verify_checks.py", "vendors", "--vendors", tmp_path / "vendor_master.csv", "--payments", tmp_path / "bank.csv",
          "--case-dir", case, "--out", output)
    triage = ("--input", output, "--case-dir", case)
    assert _json("triage.py", *triage)["findings"][0]["check_kind"] == "beneficiary_account_mismatch"
    _register(case, _write(tmp_path / "change_log.csv", CHANGE), "internal_accounting", "--role", "vendor_bank_change_log")
    assert _json("case_manager.py", *args)["active_finding_id"] is None
    state = json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]
    assert all(finding.get("check_kind") != "beneficiary_account_mismatch" for finding in state)
    _json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    _json("triage.py", *triage)
    assert "superseded_bulk_payout_finding" in _run("review_report.py", "--case-dir", case).stdout


@pytest.mark.parametrize(("changes", "expected"), [
    ([{**CHANGE, "approved_by": "MAKER"}], "self_approved_change"),
    ([{**CHANGE, "approval_date": "2026-04-10"}], "event_order_unresolved"),
    ([{**CHANGE, "approved_by": ""}], "change_status_unresolved"),
    ([{**CHANGE, "approval_status": "rejected"}], "account_mismatch"),
    ([{**CHANGE, "approval_date": "2026-04-11"}], "account_mismatch"),
    ([{**CHANGE, "old_value": "another-account"}], "change_chain_unresolved"),
    ([{**CHANGE, "change_id": "AB", "new_value": "300001"}, CHANGE], "event_order_unresolved"),
    ([{**CHANGE, "vendor_id": "V2"}], "change_scope_unresolved"),
])
def test_reassessment_adversarial_change_evidence(tmp_path: Path, changes: list[dict[str, str]], expected: str) -> None:
    case = _case(tmp_path)
    args = _start(case, tmp_path)
    _register(case, _write(tmp_path / "change_log.csv", *changes), "internal_accounting", "--role", "vendor_bank_change_log")
    result = _json("case_manager.py", *args)["assessment"]
    assert result["state"] == expected
    assert result["hypothesis_status"] != "refuted"
    if result["hypothesis_status"] == "insufficient_evidence":
        assert result["next_evidence"]
        assert result["alternative_status"] == "untested"
