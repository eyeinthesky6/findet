"""No network or model calls. Reproduce the six dated supplier checks."""
import shutil
import sys
from pathlib import Path

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "scripts"))

import close_receipt
import skill_package


def test_coverage_changes_only_with_dated_records() -> None:
    for month, count in enumerate((7, 15, 23, 31, 39, 44), start=4):
        result = close_receipt.review(month)
        assert result["check"] == "vendors"
        assert result["rows"] == [6 if month < 6 else 7, count, 5 if month == 9 else 0]
        assert max(int(n[:2]) for n in result["input_hashes"]) == month
        assert result["staff_coverage"] == ("excerpt" if month == 9 else "unavailable")
        leads = {x["kind"]: x for x in result["leads"]}
        assert set(leads["shared_beneficiary_or_tax_id"]["vendors"]) == {"V07", "V08"}
        assert ("vendor_employee_bank_overlap" in leads) == (month == 9)
        if month == 9:
            assert leads["vendor_employee_bank_overlap"]["vendors"] == ["V18"]
        assert all("excess_amount" not in x and x["evidence"] for x in leads.values())


def test_missing_changed_and_skipped_records_cannot_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "records"
    shutil.copytree(close_receipt.DATA / "records", folder)
    file = folder / "09" / "payroll.tab"
    file.rename(folder / "pending.tab")
    assert close_receipt.review(8, folder)["staff_coverage"] == "unavailable"
    with pytest.raises(ValueError, match="Missing"):
        close_receipt.review(9, folder)
    file.write_text("empty", encoding="utf-8")
    with pytest.raises(ValueError, match="Changed"):
        close_receipt.review(9, folder)
    monkeypatch.setattr(close_receipt, "check_vendor_beneficiaries", lambda *a, **k: {})
    with pytest.raises(ValueError, match="Missing check"):
        close_receipt.review(8, folder)


def test_experiment_is_not_in_installed_inventory() -> None:
    dev = {p.relative_to(ROOT).as_posix() for p in close_receipt.DATA.rglob("*") if p.is_file()}
    dev.add("eval/close_receipt.py")
    assert dev.isdisjoint(skill_package.runtime_names([*skill_package.local_names(ROOT), *dev]))
