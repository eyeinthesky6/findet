from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _run(script: str, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / script), *map(str, args)],
        capture_output=True, encoding="utf-8",
    )


def _case(tmp_path: Path) -> Path:
    case = tmp_path / "case"
    result = _run(
        "case_manager.py", "init", "--case-dir", case, "--case-id", "isolation", "--title", "Local failure test",
        "--concern", "Check independent paths", "--period", "2026-04", "--business", "Synthetic company",
        "--objective", "Exercise recovery", "--authorized-root", tmp_path,
    )
    assert result.returncode == 0, result.stderr
    return case


def _input(case: Path, name: str, rows: list[dict[str, Any]]) -> Path:
    path = case / "working" / f"{name}.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def _check(case: Path, command: str, *args: str | Path) -> dict[str, Any]:
    result = _run("verify_checks.py", command, "--case-dir", case, "--default-currency", "INR", *args)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_missing_employee_identity_leaves_only_affected_amounts_unresolved(tmp_path: Path) -> None:
    case = _case(tmp_path)
    register = _input(case, "payroll", [
        {"employee_id": "E1", "bank_account": "SHARED", "net_pay": 10000},
        {"employee_id": "E2", "bank_account": "SHARED", "net_pay": 20000},
        {"employee_id": "E3", "bank_account": "EXACT", "net_pay": 30000},
    ])
    bank = _input(case, "bank", [{"bank_account": "SHARED", "amount": 30000}, {"employee_id": "E3", "amount": 29000}])
    result = _check(case, "payroll", "--payroll-register", register, "--bank-payments", bank)
    assert any(gap["kind"] == "payroll_bank_identity_unresolved" for gap in result["coverage_limitations"])
    assert {(f["employee_key"], f["excess_amount"]) for f in result["findings"]} == {("ID:E3", "1000.00")}


def test_unmapped_tax_section_leaves_gst_and_bank_matching_running(tmp_path: Path) -> None:
    case = _case(tmp_path)
    sales = _input(case, "sales", [{"return_period": "2026-04", "taxable_value": 1000}])
    gstr1 = _input(case, "gstr1", [{"return_period": "2026-04", "taxable_value": 900}])
    tds = _input(case, "tds", [{"tds_section": "UNMAPPED", "gross_amount": 100000, "tds_deducted": 0}])
    tax = _check(case, "tax-crossfile", "--sales-register", sales, "--gstr1", gstr1, "--books-tds", tds)
    assert any(gap["kind"] == "tds_section_screen_unavailable" for gap in tax["coverage_limitations"])
    assert [(f["kind"], f["excess_amount"]) for f in tax["findings"]] == [("gst_outward_sales_gstr1_3b_mismatch", "100.00")]

    invoice = _input(case, "invoice", [{"invoice_id": "A-1", "vendor_id": "V1", "date": "2026-04-01", "amount": 500}])
    payment = _input(case, "payment", [{"payment_id": "P-1", "invoice_ref": "A-1", "vendor_id": "V1", "date": "2026-04-02", "amount": 500}])
    assert _check(case, "match", "--invoices", invoice, "--payments", payment)["input_summary"]["matched_exact"] == 1


def test_excel_write_failure_leaves_reviewable_markdown_and_an_explicit_partial_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    case = _case(tmp_path)
    args = ["report", "--case-dir", str(case), "--xlsx"]
    generated = _run("case_manager.py", *args)
    assert generated.returncode == 0, generated.stderr
    report_file = case / "reports" / "isolation-report.md"
    excel_file = report_file.with_suffix(".xlsx")
    old_excel = excel_file.read_bytes()
    saved_findings = (case / "findings.json").read_bytes()

    monkeypatch.syspath_prepend(str(SCRIPTS))
    import case_manager
    import export_excel

    def locked_workbook(*args: Any, **kwargs: Any) -> None:
        raise PermissionError("workbook is locked")

    with monkeypatch.context() as patch:
        patch.setattr(export_excel, "write_multi_sheet_xlsx", locked_workbook)
        assert case_manager.main(args) == 2
    output = capsys.readouterr()
    assert output.out, output.err
    partial = json.loads(output.out)
    assert partial["status"] == "partial_report"
    assert partial["xlsx_status"] == "failed" and "workbook is locked" in partial["xlsx_error"]
    assert Path(partial["report_path"]) == report_file and "xlsx_path" not in partial
    assert report_file.is_file() and excel_file.read_bytes() == old_excel
    assert (case / "findings.json").read_bytes() == saved_findings

    automatic = _run("review_report.py", "--case-dir", case)
    assert automatic.returncode == 1 and "xlsx_export_failed" in automatic.stdout
    markdown = _run("review_report.py", "--case-dir", case, "--markdown-only")
    assert markdown.returncode == 0, markdown.stdout or markdown.stderr
    markdown_result = json.loads(markdown.stdout)
    assert markdown_result["passed"] and markdown_result["xlsx_path"] is None

    retry = _run("case_manager.py", *args)
    assert retry.returncode == 0 and json.loads(retry.stdout)["status"] == "reported"
    assert _run("review_report.py", "--case-dir", case).returncode == 0


@pytest.mark.parametrize("contents", [None, "{", "{}"], ids=["missing", "broken-json", "missing-record-list"])
def test_invalid_case_state_blocks_both_report_formats(tmp_path: Path, contents: str | None) -> None:
    case = _case(tmp_path)
    findings = case / "findings.json"
    if contents is None:
        findings.unlink()
    else:
        findings.write_text(contents, encoding="utf-8")
    for script, extra in (("case_manager.py", ("report", "--xlsx")), ("export_excel.py", ())):
        finished = _run(script, *extra, "--case-dir", case)
        assert finished.returncode == 2
    assert not any((case / "reports").iterdir())


def test_markdown_and_excel_cannot_share_an_output_file(tmp_path: Path) -> None:
    case = _case(tmp_path)
    path = case / "reports" / "same-file.xlsx"
    result = _run("case_manager.py", "report", "--case-dir", case, "--out", path, "--xlsx")
    assert result.returncode == 2
    assert not path.exists()


def test_tampered_evidence_blocks_both_review_modes(tmp_path: Path) -> None:
    case = _case(tmp_path)
    source = tmp_path / "payments.csv"
    source.write_text("record_id,date,amount,currency\nP1,2026-04-01,500,INR\n", encoding="utf-8")
    registered = _run(
        "case_manager.py", "add-evidence", "--case-dir", case, "--file", source,
        "--source-owner", "Bank", "--period", "2026-04", "--independence", "independent_financial",
    )
    assert registered.returncode == 0, registered.stderr
    _check(case, "duplicates", "--input", source)
    assert _run("case_manager.py", "report", "--case-dir", case, "--xlsx").returncode == 0
    assert _run("review_report.py", "--case-dir", case).returncode == 0

    source.write_text("record_id,date,amount,currency\nP1,2026-04-01,5,INR\n", encoding="utf-8")
    for extra in ((), ("--markdown-only",)):
        result = _run("review_report.py", "--case-dir", case, *extra)
        assert result.returncode == 1
        assert any(issue["kind"] == "evidence_integrity" for issue in json.loads(result.stdout)["errors"])


@pytest.mark.parametrize(("script", "extra"), [("case_manager.py", ("report",)), ("export_excel.py", ())])
def test_report_output_cannot_replace_live_case_state(tmp_path: Path, script: str, extra: tuple[str, ...]) -> None:
    case = _case(tmp_path)
    findings = case / "findings.json"
    original = findings.read_bytes()
    result = _run(script, *extra, "--case-dir", case, "--out", findings)
    assert result.returncode == 2
    assert findings.read_bytes() == original
    assert _run("case_manager.py", "report", "--case-dir", case, "--xlsx").returncode == 0


def test_damaged_workbook_input_leaves_markdown_reviewable(tmp_path: Path) -> None:
    case = _case(tmp_path)
    broken = case / "working" / "gst-export.json"
    broken.write_text("{", encoding="utf-8")
    result = _run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "partial_report"
    assert _run("review_report.py", "--case-dir", case, "--markdown-only").returncode == 0
    assert _run("review_report.py", "--case-dir", case).returncode == 1


def test_missing_companion_after_success_blocks_paired_review(tmp_path: Path) -> None:
    case = _case(tmp_path)
    result = _run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    assert result.returncode == 0, result.stderr
    Path(json.loads(result.stdout)["xlsx_path"]).unlink()
    paired = _run("review_report.py", "--case-dir", case)
    assert paired.returncode == 1 and "missing_xlsx" in paired.stdout
    assert _run("review_report.py", "--case-dir", case, "--markdown-only").returncode == 0
