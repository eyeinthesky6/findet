from __future__ import annotations

import csv
import json
import subprocess
import sys
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

from pytest_support import pytest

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
    response = json.loads(result.stdout)
    assert isinstance(response, dict)
    return response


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


def _import_mutation_target(name: str, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    # Mutmut uses repository-relative names. A system package named scripts can shadow them.
    try:
        return import_module(f"scripts.{name}")
    except ModuleNotFoundError as exc:
        if exc.name not in {"scripts", "scripts.checks", f"scripts.{name}"}:
            raise
        return import_module(name)


def test_payout_approval_around_posting_date(monkeypatch: pytest.MonkeyPatch) -> None:
    assess_payout = _import_mutation_target("checks.payout_reassessment", monkeypatch).assess_payout

    prior_day = assess_payout("P1", [PAYMENT], [MASTER], [{**CHANGE, "approval_date": "2026-04-09"}], "%Y-%m-%d")
    assert prior_day["state"] == "approved_change_explains_payout"
    assert prior_day["finding_kind"] is None
    same_day = assess_payout("P1", [PAYMENT], [MASTER], [{**CHANGE, "approval_date": "2026-04-10"}], "%Y-%m-%d")
    assert same_day["state"] == "event_order_unresolved"
    next_day = assess_payout("P1", [PAYMENT], [MASTER], [{**CHANGE, "approval_date": "2026-04-11"}], "%Y-%m-%d")
    assert next_day["state"] == "account_mismatch"
    assert next_day["finding_kind"] == "payout_effective_account_mismatch"
    baseline_day = {**CHANGE, "change_date": MASTER["as_of_date"], "approval_date": MASTER["as_of_date"]}
    assert assess_payout("P1", [PAYMENT], [MASTER], [baseline_day], "%Y-%m-%d")["state"] == "event_order_unresolved"


def test_matching_keeps_currencies_separate_and_spends_each_payment_once(monkeypatch: pytest.MonkeyPatch) -> None:
    check_invoice_payment_matching = _import_mutation_target("checks.matching", monkeypatch).check_invoice_payment_matching

    invoice = {"invoice_id": "I1", "invoice_no": "N1", "vendor_id": "V1", "date": "2026-04-09",
               "amount": "50000", "currency": "INR"}
    foreign = check_invoice_payment_matching([invoice], [{**PAYMENT, "invoice_ref": "N1", "currency": "USD"}])
    assert foreign["input_summary"]["matched_exact"] == 0
    assert foreign["input_summary"]["unmatched_open_invoices"] == 1
    assert foreign["input_summary"]["unmatched_payments"] == 1

    second = {**invoice, "invoice_id": "I2", "invoice_no": "N2", "date": "2026-04-08"}
    paid = check_invoice_payment_matching([invoice, second], [PAYMENT])
    assert paid["input_summary"]["matched_exact"] == 1
    assert paid["input_summary"]["unmatched_open_invoices"] == 1
    assert paid["input_summary"]["unmatched_payments"] == 0

    another_payment = {**PAYMENT, "payment_id": "P2", "date": "2026-04-11"}
    extra = check_invoice_payment_matching([invoice], [PAYMENT, another_payment])
    assert extra["input_summary"]["matched_exact"] == 1
    assert extra["input_summary"]["unmatched_open_invoices"] == 0
    assert extra["input_summary"]["unmatched_payments"] == 1

    split = check_invoice_payment_matching(
        [invoice],
        [{**PAYMENT, "amount": "20000", "invoice_ref": "N1"},
         {**another_payment, "amount": "30000", "invoice_ref": "N1"}],
    )
    assert split["input_summary"]["matched_split_or_batch"] == 1
    assert split["input_summary"]["unmatched_payments"] == 0

    net_payment = {**PAYMENT, "amount": "49000"}
    net = check_invoice_payment_matching([invoice, second], [net_payment], deduction_rates=[Decimal("0.02")])
    assert net["input_summary"]["matched_net_of_deduction"] == 1
    assert net["input_summary"]["unmatched_open_invoices"] == 1
    assert net["input_summary"]["unmatched_payments"] == 0


def test_report_rounding_requires_a_grounded_amount(monkeypatch: pytest.MonkeyPatch) -> None:
    is_amount_grounded = _import_mutation_target("review_report", monkeypatch)._is_amount_grounded

    rounded = {"value": Decimal("120000"), "scaled": True, "tolerance": Decimal("5000")}
    assert is_amount_grounded(rounded, {Decimal("115000")})
    assert not is_amount_grounded(rounded, {Decimal("114999")})
    assert not is_amount_grounded({**rounded, "scaled": False}, {Decimal("115000")})
    assert is_amount_grounded({**rounded, "scaled": False}, {Decimal("120000")})
    assert not is_amount_grounded({**rounded, "tolerance": Decimal("0")}, {Decimal("115000")})
    assert not is_amount_grounded({**rounded, "value": None}, {Decimal("120000")})
    with localcontext() as context:
        context.rounding = ROUND_HALF_EVEN
        assert is_amount_grounded({**rounded, "value": Decimal("110000")}, {Decimal("105000")})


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


def test_process_exit_during_task_write_preserves_saved_audit(tmp_path: Path) -> None:
    case = _case(tmp_path)
    args = _start(case, tmp_path)
    finding = _json("case_manager.py", *args)["active_finding_id"]
    assert finding
    upsert = ("upsert-task", "--case-dir", case)
    _json("case_manager.py", *upsert, "--id", "T-1", "--title", "Check approval history", "--status", "pending")
    update = (*upsert, "--id", "T-2", "--title", "Check delivery", "--status", "pending")
    state_names = ("evidence-manifest.json", "findings.json", "tasks.json")
    saved = {name: (case / name).read_bytes() for name in state_names}

    stopped = subprocess.run(
        [sys.executable, "-B", "-c",
         "import os, sys\n"
         "import case_manager, finmath\n"
         "replace = finmath._os_replace_with_retry\n"
         "def stop_before_replace(source, destination):\n"
         "    if destination.name == 'tasks.json':\n"
         "        os._exit(73)\n"
         "    replace(source, destination)\n"
         "finmath._os_replace_with_retry = stop_before_replace\n"
         "raise SystemExit(case_manager.main(sys.argv[1:]))\n",
         *map(str, update)],
        cwd=SCRIPTS, timeout=15, capture_output=True, encoding="utf-8",
    )
    assert stopped.returncode == 73, stopped.stderr or stopped.stdout
    assert {name: (case / name).read_bytes() for name in state_names} == saved

    state = _json("case_manager.py", "resume", "--case-dir", case, "--json")
    assert state["integrity_ok_count"] == state["evidence_count"] == 2
    assert state["findings_total"] == 1
    assert [task["id"] for task in state["pending_tasks"]] == ["T-1"]
    assert _json("case_manager.py", *update)["id"] == "T-2"
    assert _json("case_manager.py", *update)["id"] == "T-2"
    assert _json("case_manager.py", *args)["active_finding_id"] == finding
    state = _json("case_manager.py", "resume", "--case-dir", case, "--json")
    assert state["findings_total"] == 1
    assert [task["id"] for task in state["pending_tasks"]] == ["T-1", "T-2"]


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


def test_grounding_collects_ebitda_income_expense_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    review = _import_mutation_target("review_report", monkeypatch)
    grounded: dict[str, set[Decimal]] = {}
    review._collect_grounded_decimals(
        {"currency": "INR", "gl": {"ebitda": "16146401", "core_ebitda": "6381137",
                                   "other_income": "9765264", "operating_expenses": "227667593",
                                   "product_core_ebitda": "-414666"}},
        grounded, currency="")
    assert Decimal("16146401") in grounded["INR"]
    assert Decimal("6381137") in grounded["INR"]
    assert Decimal("9765264") in grounded["INR"]
    assert Decimal("227667593") in grounded["INR"]
    # Magnitude cited for a negative-carried loss still grounds.
    mention = {"value": Decimal("414666"), "scaled": False, "tolerance": Decimal("0")}
    assert review._is_amount_grounded(mention, grounded["INR"])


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
