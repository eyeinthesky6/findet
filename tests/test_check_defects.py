"""Checks that once missed a problem, or raised a false one, on ordinary records."""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from cfo_brief import build_cfo_brief  # noqa: E402
from checks.ar_close import check_ar_close_controls  # noqa: E402
from checks.controller import check_controller_audit  # noqa: E402
from checks.duplicates import check_duplicates  # noqa: E402
from checks.finance_ops import check_cfo_cashflow_forecast, check_finance_ops_summary  # noqa: E402
from checks.forensics import check_forensic_red_flags  # noqa: E402
from checks.fpa_marketplace import check_fpa_and_marketplace  # noqa: E402
from checks.payroll import check_payroll_reconciliation  # noqa: E402
from checks.vendors import check_vendor_beneficiaries  # noqa: E402
from finance_plan import _project, _scenario  # noqa: E402
from finmath import FinDataError  # noqa: E402
from invoice_match import match_invoices  # noqa: E402
from mrp_netting import read_on_hand  # noqa: E402

Row = dict[str, Any]


def kinds(result: Row, group: str = "findings") -> list[str]:
    return [item["kind"] for item in result[group]]


def gaps(result: Row) -> list[str]:
    return kinds(result, "coverage_limitations")


# Payments that mention cash

def paid(vendor: str, memo: str = "", **extra: Any) -> Row:
    return {"payment_id": "P1", "vendor_id": "V1", "vendor_name": vendor, "date": "2026-03-02", "amount": "9400.50",
            "currency": "GBP", "memo": memo, "beneficiary_account": "99998888", "payment_mode": "BACS", **extra}


@pytest.mark.parametrize(("vendor", "memo"), [("Booker Cash & Carry Ltd", "stock"), ("Hill Foods", "less 2% cash discount")])
def test_a_transfer_that_mentions_cash_is_still_checked(vendor: str, memo: str) -> None:
    master = [{"vendor_id": "V1", "vendor_name": vendor, "bank_account": "11112222", "currency": "GBP"}]
    assert "beneficiary_account_mismatch" in kinds(check_vendor_beneficiaries(master, [paid(vendor, memo)]))
    twice = [paid(vendor, memo, invoice_no="A1"), paid(vendor, memo, invoice_no="A1", payment_id="P2")]
    assert "exact_duplicate_invoice_or_payment" in kinds(check_duplicates(twice))


@pytest.mark.parametrize("entry", [{"vendor_name": "Petty cash"}, {"memo": "Petty cash voucher 12"}, {"record_type": "petty_cash"}])
def test_real_petty_cash_stays_out_and_is_listed(entry: Row) -> None:
    row = {**paid("Hill Foods"), "beneficiary_account": "", "payment_mode": "", **entry}
    for result in (check_duplicates([row, {**row, "payment_id": "P2"}]), check_vendor_beneficiaries([], [row]),
                   check_forensic_red_flags(payments=[row])):
        assert "petty_cash_excluded" in kinds(result, "lookalikes_filtered")
        assert not result["findings"]


def test_a_shop_named_cash_and_carry_is_not_a_cash_payment() -> None:
    def daily(**extra: Any) -> list[str]:
        row = {"vendor_name": "Booker Cash & Carry", "date": "2026-03-02", "amount": "25000", "currency": "INR", **extra}
        return kinds(check_finance_ops_summary([row], jurisdiction="IN", cash_daily_limit=Decimal("10000")))
    named, in_cash = daily(), daily(memo="paid in cash")
    assert len(in_cash) > len(named)


# Which way money moves

def forecast(rows: list[Row], cash: str = "240000", **extra: Any) -> Row:
    return check_cfo_cashflow_forecast(rows, cash_balance=cash, as_of_date="2026-03-31", default_currency="GBP", **extra)


def gbp(result: Row) -> Row:
    summary: Row = result["input_summary"]["currency_summary"]["GBP"]
    return summary


def moves(field: str, came_in: str, went_out: str) -> list[Row]:
    return [{"date": "2026-03-02", "amount": "50000", field: came_in}, {"date": "2026-03-16", "amount": "65000", field: went_out}]


@pytest.mark.parametrize(("field", "came_in", "went_out"), [
    ("direction", "Money in", "Money out"), ("dr_cr", "C", "D"), ("direction", "received", "paid"),
    ("txn_type", "Deposit", "Card payment"), ("direction", "PAID_IN", "Direct Debit")])
def test_common_direction_words_are_read(field: str, came_in: str, went_out: str) -> None:
    summary = gbp(forecast(moves(field, came_in, went_out)))
    assert (summary["total_inflows"], summary["total_outflows"]) == ("50000.00", "65000.00")


def test_an_unknown_direction_word_is_asked_about() -> None:
    with pytest.raises(FinDataError, match="'Zug'"):
        forecast(moves("direction", "Money in", "Zug"))
    # One reversal with a minus sign does not make the other amounts signed.
    with pytest.raises(FinDataError, match="'Zug'"):
        forecast([*moves("direction", "Zug", "Money out"), {"date": "2026-03-20", "amount": "-5", "direction": "Zug"}])


def test_signed_amounts_need_no_direction_word() -> None:
    signed = [{"date": "2026-03-02", "amount": "50000", "txn_type": "Interest"}, {"date": "2026-03-16", "amount": "-65000", "txn_type": "Card payment"}]
    for rows in (signed, [signed[0], {**signed[1], "txn_type": "Fee"}]):
        summary = gbp(forecast(rows))
        assert (summary["total_inflows"], summary["total_outflows"]) == ("50000.00", "65000.00")


# Runway

def rent(*days: str) -> list[Row]:
    return [{"date": day, "amount": "60000", "direction": "outflow"} for day in days]


def test_monthly_costs_cover_whole_months() -> None:
    result = forecast(rent("2026-01-01", "2026-02-01", "2026-03-01"))
    assert gbp(result)["observed_days"] == 90
    assert (gbp(result)["weekly_net_burn"], gbp(result)["runway_weeks"]) == ("14000.00", "17.1")
    assert not result["findings"]
    assert "short_cash_runway" in kinds(forecast(rent("2026-01-01", "2026-02-01", "2026-03-01"), cash="100000"))


def test_a_long_gap_does_not_stretch_the_history() -> None:
    days = [f"2026-01-{day:02d}" for day in range(1, 11)] + ["2026-03-31"]
    assert gbp(forecast(rent(*days)))["observed_days"] <= 91


def test_one_payment_date_leaves_runway_unknown() -> None:
    result = forecast(rent("2026-03-01"))
    assert gbp(result)["runway_weeks"] is None and gbp(result)["weekly_net_burn"] is None
    assert "cash_history_too_short" in gaps(result)
    weeks = result["input_summary"]["rolling_13_week_forecast"]["GBP"]
    assert all(week["closing_cash"] is None for week in weeks)
    brief = build_cfo_brief(company_id="a", entity="A", period="2026-03", currency="GBP", cashflow_json=result)
    assert any("one date only" in limit for limit in brief["limitations"])
    # Dated bills can still be scheduled, with the runway left unknown.
    dated = forecast(rent("2026-03-01"), open_invoices=[bill("50000")])
    assert "cash_history_too_short" not in gaps(dated) and gbp(dated)["cash_outlook"]["trough_cash"] == "190000.00"
    assert gbp(dated)["runway_weeks"] is None and "one date only" in gbp(dated)["runway_unknown_reason"]
    # Cash already below the minimum is still reported.
    assert "cash_buffer_breach" in kinds(forecast(rent("2026-03-01"), min_cash_buffer="300000"))


# Credit notes in the cash forecast

def bill(amount: str, party: str = "Mill Ltd", side: str = "AP", **extra: Any) -> Row:
    return {"date": "2026-03-10", "due_date": "2026-04-10", "amount": amount, "ledger_side": side,
            "vendor_name" if side == "AP" else "customer_name": party, "currency": "GBP", **extra}


def test_open_credit_notes_reduce_the_same_party() -> None:
    result = forecast([], cash="10000", open_invoices=[bill("50000"), bill("45000", record_type="credit_note")])
    assert gbp(result)["open_ap_upcoming"] == "5000.00" and not result["findings"]
    assert "open_credits_netted" in gaps(result)
    customer = forecast([], cash="10000", open_invoices=[bill("900", side="AR"), bill("-200", side="AR", record_type="credit_note")])
    assert gbp(customer)["open_ar_upcoming"] == "700.00"


@pytest.mark.parametrize("credit", [{"party": "Other Ltd"}, {"side": "AR"}, {"party": ""}])
def test_a_credit_from_someone_else_is_left_out_and_stated(credit: Row) -> None:
    result = forecast([], cash="10000", open_invoices=[bill("50000"), bill("45000", record_type="credit_note", **credit)])
    assert gbp(result)["open_ap_upcoming"] == "50000.00"
    assert "projected_cash_crunch" in kinds(result) and "open_credits_left_out" in gaps(result)


# Invoices against one delivery

PO = [{"po_id": "PO-1", "line": "1", "description": "Blue widget", "qty": "100", "unit_price": "5"}]
RECEIVED = ([{"id": "R1", "po_id": "PO-1", "status": "posted"}], [{"receipt_id": "R1", "po_line": "1", "qty_received": "100"}])


def match(*quantities: str, receipts: bool = True) -> list[Row]:
    records = [{"invoice": {"invoice_number": f"INV-{n}", "purchase_order": "PO-1",
                            "lines": [{"description": "Blue widget", "quantity": qty, "unit_price": "5"}]}}
               for n, qty in enumerate(quantities, 1)]
    invoices: list[Row] = match_invoices(records, PO, *(RECEIVED if receipts else ()))["invoices"]
    return invoices


def test_one_delivery_cannot_support_two_bills() -> None:
    first, second = match("100", "100")
    assert (first["status"], second["status"]) == ("matched", "on_hold")
    assert second["lines"][0]["reasons"] == ["qty_over_received", "qty_over_ordered"]
    assert second["lines"][0]["earlier_invoices"] == ["INV-1"]
    assert match("100", "100", receipts=False)[1]["lines"][0]["reasons"] == ["qty_over_ordered"]


def test_part_bills_and_credits_within_the_delivery_match() -> None:
    assert [row["status"] for row in match("60", "40")] == ["matched", "matched"]
    assert [row["status"] for row in match("100", "-100", "100")] == ["matched"] * 3


# Payroll register

MINA = {"employee_id": "E3", "employee_name": "Mina", "gross_pay": "30000", "net_pay": "27000", "currency": "GBP"}
MINA_PAID = {"employee_id": "E3", "employee_name": "Mina", "amount": "27000", "currency": "GBP"}


def repeats(register: list[Row], bank: list[Row] | None) -> list[Row]:
    result = check_payroll_reconciliation(register, bank_payments=bank, default_currency="GBP")
    return [f for f in result["findings"] if f["kind"] == "repeated_payroll_register_entry"]


def test_an_employee_listed_and_paid_twice_is_reported() -> None:
    (finding,) = repeats([MINA, MINA], [MINA_PAID, MINA_PAID])
    assert (finding["excess_amount"], finding["status"], finding["severity"]) == ("27000.00", "unexplained_anomaly", "high")
    (unpaid,) = repeats([MINA, MINA], None)
    assert unpaid["severity"] == "medium"


def test_separate_pay_runs_are_not_repeats() -> None:
    bank = [MINA_PAID, MINA_PAID]
    for field, one, two in (("period", "2026-01", "2026-02"), ("date", "2026-01-09", "2026-01-16")):
        assert not repeats([{**MINA, field: one}, {**MINA, field: two}], bank)
    same_period = [{**MINA, "period": "2026-01", "date": day} for day in ("2026-01-30", "2026-01-31")]
    assert len(repeats(same_period, bank)) == 1
    assert not repeats([MINA, {**MINA, "net_pay": "500", "gross_pay": "500"}], [MINA_PAID, {**MINA_PAID, "amount": "500"}])


# Equity roll-forward

def books(**accounts: int) -> list[Row]:
    types = {"cash": "asset", "capital": "equity", "retained earnings": "equity", "drawings": "equity", "sales": "revenue", "costs": "expense"}
    return [{"account_name": name.replace("_", " "), "account_type": types[name.replace("_", " ")], "currency": "GBP",
             "debit": str(max(net, 0)), "credit": str(max(-net, 0))} for name, net in accounts.items()]


def roll_forward(prior: list[Row], current: list[Row]) -> list[Row]:
    result = check_controller_audit(current, prior_trial_balance=prior, default_currency="GBP")
    return [f for f in result["findings"] if f["kind"] == "retained_earnings_rollforward_mismatch"]


def test_ordinary_equity_movements_tie() -> None:
    january = books(cash=130000, drawings=20000, capital=-100000, sales=-50000)
    assert not roll_forward(january, books(cash=150000, drawings=30000, capital=-100000, sales=-80000))
    # The next year opens with last year's profit, net of drawings, in retained earnings.
    assert not roll_forward(january, books(cash=170000, capital=-100000, retained_earnings=-30000, sales=-40000))


def test_unexplained_equity_is_still_reported() -> None:
    january = books(cash=130000, drawings=20000, capital=-100000, sales=-50000)
    (finding,) = roll_forward(january, books(cash=157000, drawings=30000, capital=-107000, sales=-80000))
    assert finding["excess_amount"] == "7000.00"


def test_a_stock_allowance_is_not_negative_stock() -> None:
    def stock(name: str) -> list[str]:
        return kinds(check_controller_audit([
            {"account_name": name, "account_type": "asset", "debit": "0", "credit": "10000", "currency": "GBP"}], default_currency="GBP"))
    assert "negative_inventory_balance" not in stock("Allowance for obsolete inventory")
    assert "negative_inventory_balance" in stock("Inventory")


# Stock in more than one place

def test_stock_rows_add_up_and_unreadable_rows_are_listed() -> None:
    totals, rejected, warnings = read_on_hand([
        {"sku": "A", "qty": "90"}, {"sku": "A", "qty": "30"}, {"sku": "B", "qty": "5"}, {"sku": "B", "qty": "lots"}, {"sku": "", "qty": "4"}])
    assert totals == {"A": Decimal("120"), "B": Decimal("5")}
    assert [w["sku"] for w in warnings] == ["A"]
    assert [r["reason"] for r in rejected] == ["unreadable quantity", "missing sku"]


# Costs written as negative numbers

def brief(costs: list[str], overheads: str) -> Row:
    rows = [{"account": "Sales", "amount": "1000000"}, *({"account": "Cost of sales", "amount": c} for c in costs), {"account": "Overheads", "amount": overheads}]
    return build_cfo_brief(company_id="a", entity="A", period="2026-03", currency="GBP", pnl_rows=rows,
                           coa_roles={"sales": "revenue", "cost of sales": "cogs", "overheads": "opex"})


def test_negative_costs_are_deducted_and_disclosed() -> None:
    for costs, overheads in ((["-600000"], "-250000"), (["600000"], "250000")):
        kpis = brief(costs, overheads)["kpis"]
        assert (kpis["gross_profit"], kpis["gross_margin_pct"], kpis["operating_profit"]) == ("400000.00", "40.00", "150000.00")
    assert any("Cost of sales" in limit for limit in brief(["-600000"], "-250000")["limitations"])
    # One supplier credit among positive costs keeps its usual meaning and needs no question.
    ordinary = brief(["650000", "-50000"], "250000")
    assert ordinary["kpis"]["gross_profit"] == "400000.00" and not any("signs" in limit for limit in ordinary["limitations"])


@pytest.mark.parametrize(("returned", "fee"), [("100", "210"), ("-100", "-210")])
def test_marketplace_deductions_read_the_same_with_either_sign(returned: str, fee: str) -> None:
    orders = [{"batch_id": "B1", "gmv": "1500", "returns": returned, "commission": fee, "currency": "GBP"}]

    def settle(amount: str) -> list[str | None]:
        result = check_fpa_and_marketplace(marketplace_orders=orders, default_currency="GBP",
                                           marketplace_settlements=[{"batch_id": "B1", "net_settlement": amount, "currency": "GBP"}])
        return [f["excess_amount"] for f in result["findings"]]
    assert settle("1190") == []
    assert settle("1000") == ["190.00"]


# Accrual reversals

ACCRUED = {"date": "2026-01-31", "account_code": "2100", "narration": "Accrued rent", "credit": "1200", "currency": "GBP"}


@pytest.mark.parametrize(("entry", "missing"), [
    ({"narration": "Reversed January rent", "debit": "1200"}, False),
    ({"narration": "Reversing entry", "debit": "1200"}, False),
    ({"narration": "Opening entry", "debit": "1200"}, False),
    ({"narration": "Opening entry", "credit": "1200"}, True),
    ({"narration": "Opening entry", "debit": "1200", "account_code": "9999"}, True),
    ({"narration": "January rent not yet reversed", "credit": "1200"}, True),
    ({"narration": "Reversed January rent", "debit": "900"}, True)])
def test_accrual_reversal_wording(entry: Row, missing: bool) -> None:
    later = {"date": "2026-02-01", "account_code": "2100", "currency": "GBP", **entry}
    found = kinds(check_ar_close_controls(journals=[ACCRUED, later], default_currency="GBP"))
    assert ("unreversed_prior_month_accrual" in found) is missing


# Planning

def test_a_one_off_cost_lowers_profit_and_cash() -> None:
    name, drivers = _scenario({"name": "Office move", "one_off_cost": "5000"}, "GBP")
    kpis = {"currency": "GBP", "revenue": "100000", "gross_profit": "40000", "operating_profit": "15000", "cash_balance": "50000"}
    base, moved = _project(kpis, "Base", {})["projected"], _project(kpis, name, drivers)["projected"]
    for key in ("operating_profit", "cash_balance"):
        assert Decimal(base[key]) - Decimal(moved[key]) == 5000
    with pytest.raises(FinDataError):
        _scenario({"name": "Office move", "one_off_cost": "-1"}, "GBP")
