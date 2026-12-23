"""No company is taken to be Indian, and size limits follow the company's own figures."""
import sys
from decimal import Decimal
from pathlib import Path

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from checks.fpa_marketplace import check_fpa_and_marketplace  # noqa: E402
from finmath import FinDataError  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402
from verify_checks import _owner_variance_limit  # noqa: E402


def test_company_currency_is_never_assumed_or_erased(tmp_path: Path) -> None:
    store = FinDetStateStore(tmp_path)
    store.upsert_company(company_id="co", name="Co", default_currency="")
    assert store.company_defaults("co")["default_currency"] == ""
    store.upsert_company(company_id="co", name="Co", default_currency="gbp")
    store.upsert_company(company_id="co", name="Co", default_currency="")
    assert store.company_defaults("co")["default_currency"] == "GBP"


def test_value_needs_a_known_currency(tmp_path: Path) -> None:
    store = FinDetStateStore(tmp_path)
    store.upsert_company(company_id="co", name="Co", default_currency="")
    outcome = {"company_id": "co", "outcome_id": "O1", "decision_id": "", "user_decision": "accepted", "value_category": "potential_opportunity", "value_amount": "5"}
    with pytest.raises(FinDataError, match="currency"):
        store.record_decision_outcome(**outcome)
    store.upsert_company(company_id="co", name="Co", default_currency="AED")
    store.record_decision_outcome(**outcome)


@pytest.mark.parametrize("scale", [1, 1000])
@pytest.mark.parametrize("currency", ["INR", "AED", "GBP"])
def test_budget_differences_scale_with_the_company(scale: int, currency: str) -> None:
    def rows(*amounts: tuple[str, int]) -> list[dict[str, str]]:
        return [{"account_name": name, "amount": str(amount * scale), "currency": currency} for name, amount in amounts]

    budget, actual = rows(("Sales", 10000), ("Rent", 500), ("Tea", 100)), rows(("Sales", 10100), ("Rent", 800), ("Tea", 130))

    def found(limit: Decimal | None) -> set[str]:
        result = check_fpa_and_marketplace(budget=budget, actual=actual, min_variance_amount=limit)
        return {f["category"] for f in result["findings"]}

    assert found(None) == {"rent"}  # Rent moved by 3% of the largest line. Tea moved by 0.3%.
    assert found(Decimal(0)) == {"rent", "tea"}  # The owner's own limit always wins.


def test_the_owners_limit_applies_without_a_stated_currency() -> None:
    profile = {"investigation_thresholds": {"min_variance_amount": "25000"}}
    assert _owner_variance_limit(None, profile) == Decimal(25000)
    assert _owner_variance_limit("0", profile) == Decimal(0)
    assert _owner_variance_limit(None, {}) is None


def test_the_inbox_shows_no_made_up_currency(tmp_path: Path) -> None:
    store = FinDetStateStore(tmp_path)
    store.upsert_company(company_id="co", name="Co", default_currency="")
    store.upsert_control_gap(company_id="co", case_id="C1", gap_id="G1", process_name="Payments", gap_type="evidence_incomplete", applicable_control="Approval")
    items = store.build_decision_inbox("co")["items"]
    assert items and {i["currency"] for i in items} == {""}
