#!/usr/bin/env python3
"""Property-based financial math conservation laws, forensic math upgrades, and tooling tests."""

from __future__ import annotations

import ast
import importlib
import random
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
TOOLS_DIR = REPO_ROOT / "tools"
for _p in (SCRIPTS_DIR, TOOLS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import check_circular_imports  # noqa: E402
import report_code_hotspots  # noqa: E402
import run_math_audit  # noqa: E402
from checks.completeness import check_completeness_and_controls  # noqa: E402
from checks.controller import check_controller_audit  # noqa: E402
from checks.discrepancies import check_amount_qty_rate  # noqa: E402
from checks.duplicates import check_duplicates  # noqa: E402
from checks.finance_ops import check_cfo_cashflow_forecast, check_finance_ops_summary  # noqa: E402
from checks.forensics import _benford_z_score, check_forensic_red_flags  # noqa: E402
from checks.fpa_marketplace import check_fpa_and_marketplace  # noqa: E402
from checks.gst_reconcile import _aggregate_multiline_rows, _normalize_gst_row, check_gst_itc_reconciliation  # noqa: E402
from checks.matching import check_invoice_payment_matching  # noqa: E402
from finmath import (
    FinDataError,
    fmt_money,
    fmt_report_amount,
    normalize_address,
    normalize_email,
    normalize_phone,
    parse_decimal,
    quantize_money,
)  # noqa: E402
from map_table import _excel_serial_to_iso  # noqa: E402
from triage import _infer_check_family, _rank_key, consolidate_check_results  # noqa: E402


def _load_opt_module(name: str) -> Any | None:
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


_HYP = _load_opt_module("hypothesis")
_HYP_ST = _load_opt_module("hypothesis.strategies")
_TIME_MACHINE = _load_opt_module("time_machine")


def _format_indian_commas(whole_digits: str) -> str:
    if len(whole_digits) <= 3:
        return whole_digits
    last3 = whole_digits[-3:]
    rem = whole_digits[:-3]
    groups: list[str] = []
    while len(rem) > 2:
        groups.append(rem[-2:])
        rem = rem[:-2]
    if rem:
        groups.append(rem)
    return ",".join([*reversed(groups), last3])


def _verify_decimal_roundtrip_law(cents: int, negative: bool) -> None:
    val = (Decimal(cents) / Decimal("100")).quantize(Decimal("0.01"))
    if negative and val > Decimal("0"):
        val = -val
    formatted = fmt_money(val)
    assert parse_decimal(formatted, "amount") == val
    assert quantize_money(val) == val

    abs_str = fmt_money(abs(val))
    whole, frac = abs_str.split(".")
    indian_fmt = f"{_format_indian_commas(whole)}.{frac}"
    raw_indian = f"(Rs. {indian_fmt}/-)" if val < Decimal("0") else f"INR {indian_fmt}"
    assert parse_decimal(raw_indian, "indian_amount") == val


def _verify_split_payment_credit_conservation(
    inv_cents: int,
    credit_bps: int,
    split_bps: int,
) -> None:
    gross = (Decimal(inv_cents) / Decimal("100")).quantize(Decimal("0.01"))
    credit = quantize_money(gross * Decimal(credit_bps) / Decimal("10000"))
    net_due = gross - credit
    p1 = quantize_money(net_due * Decimal(split_bps) / Decimal("10000"))
    p2 = net_due - p1

    invoices: list[dict[str, Any]] = [
        {
            "invoice_id": "INV-PROP-1",
            "invoice_no": "INV-PROP-1",
            "vendor_id": "V-PROP",
            "vendor_name": "Prop Vendor Ltd",
            "date": "2026-04-01",
            "amount": fmt_money(gross),
            "currency": "INR",
            "_source_file": "inv.csv",
            "_source_row": 2,
        }
    ]
    if credit > Decimal("0"):
        invoices.append(
            {
                "invoice_id": "CN-PROP-1",
                "invoice_no": "CN-PROP-1",
                "invoice_ref": "INV-PROP-1",
                "vendor_id": "V-PROP",
                "vendor_name": "Prop Vendor Ltd",
                "date": "2026-04-03",
                "amount": fmt_money(-credit),
                "currency": "INR",
                "record_type": "credit_note",
                "_source_file": "inv.csv",
                "_source_row": 3,
            }
        )
    payments: list[dict[str, Any]] = []
    if p1 > Decimal("0"):
        payments.append(
            {
                "payment_id": "P-PROP-1",
                "vendor_id": "V-PROP",
                "vendor_name": "Prop Vendor Ltd",
                "invoice_ref": "INV-PROP-1",
                "date": "2026-04-05",
                "amount": fmt_money(p1),
                "currency": "INR",
                "_source_file": "pay.csv",
                "_source_row": 2,
            }
        )
    if p2 > Decimal("0"):
        payments.append(
            {
                "payment_id": "P-PROP-2",
                "vendor_id": "V-PROP",
                "vendor_name": "Prop Vendor Ltd",
                "invoice_ref": "INV-PROP-1",
                "date": "2026-04-08",
                "amount": fmt_money(p2),
                "currency": "INR",
                "_source_file": "pay.csv",
                "_source_row": 3,
            }
        )

    res = check_invoice_payment_matching(invoices, payments, default_currency="INR")
    assert res["findings"] == [], f"Unexpected findings for settled net balance: {res['findings']}"


def _verify_cashflow_conservation_law(
    opening_minor_units: int,
    horizon_weeks: int,
    items: list[tuple[bool, int, int]],
    currency: str,
    digits: int,
) -> None:
    anchor = date(2026, 6, 1)
    open_cash = Decimal(opening_minor_units).scaleb(-digits)
    open_rows: list[dict[str, Any]] = []
    expected_in = [0] * horizon_weeks
    expected_out = [0] * horizon_weeks
    for idx, (is_ap, day_off, amount_minor_units) in enumerate(items, start=1):
        due = anchor + timedelta(days=day_off)
        amt = Decimal(amount_minor_units).scaleb(-digits)
        week = max(0, day_off // 7)
        if week < horizon_weeks:
            if is_ap:
                expected_out[week] += amount_minor_units
            elif day_off >= 0:
                expected_in[week] += amount_minor_units
        open_rows.append(
            {
                "invoice_id": f"OI-{idx}",
                "vendor_name": f"Party {idx}" if is_ap else "",
                "customer_name": "" if is_ap else f"Customer {idx}",
                "ledger_side": "AP" if is_ap else "AR",
                "date": anchor.isoformat(),
                "due_date": due.isoformat(),
                "amount": format(amt, "f"),
                "currency": currency,
                "_source_file": "open.csv",
                "_source_row": idx + 1,
            }
        )

    res = check_cfo_cashflow_forecast(
        transactions=[],
        open_invoices=open_rows,
        cash_balance=format(open_cash, "f"),
        as_of_date=anchor.isoformat(),
        horizon_weeks=horizon_weeks,
        default_currency=currency,
    )
    sched = res["input_summary"]["rolling_13_week_forecast"][currency]
    assert len(sched) == horizon_weeks
    assert parse_decimal(sched[0]["opening_cash"], "open") == open_cash
    for idx, wk in enumerate(sched):
        o = parse_decimal(wk["opening_cash"], "open")
        i_val = parse_decimal(wk["projected_inflows"], "in")
        out_val = parse_decimal(wk["projected_outflows"], "out")
        c = parse_decimal(wk["closing_cash"], "close")
        assert i_val == Decimal(expected_in[idx]).scaleb(-digits)
        assert out_val == Decimal(expected_out[idx]).scaleb(-digits)
        assert o + i_val - out_val == c
        if idx + 1 < len(sched):
            next_o = parse_decimal(sched[idx + 1]["opening_cash"], "next_open")
            assert c == next_o


def _verify_gst_permutation_invariance(seed: int) -> None:
    rng = random.Random(seed)
    slabs = [
        {"txval": "10000.00", "igst": "1800.00", "cgst": "0.00", "sgst": "0.00", "cess": "0.00"},
        {"txval": "5000.00", "igst": "250.00", "cgst": "0.00", "sgst": "0.00", "cess": "0.00"},
        {"txval": "2000.00", "igst": "560.00", "cgst": "0.00", "sgst": "0.00", "cess": "0.00"},
    ]
    gstr_items_a = [{"itm_det": dict(s)} for s in slabs]
    gstr_items_b = list(gstr_items_a)
    rng.shuffle(gstr_items_b)

    books_base = [
        {
            "invoice_no": "INV-PERM-1",
            "supplier_gstin": "29AABCS1234E1ZP",
            "vendor_name": "Slab Vendor",
            "date": "2026-04-05",
            "taxable_value": s["txval"],
            "igst": s["igst"],
            "cgst": "0.00",
            "sgst": "0.00",
            "currency": "INR",
            "_source_file": "books.csv",
            "_source_row": idx + 2,
        }
        for idx, s in enumerate(slabs)
    ]
    books_shuffled = list(books_base)
    rng.shuffle(books_shuffled)

    def _run(book_rows: list[dict[str, Any]], items: list[dict[str, Any]]) -> dict[str, Any]:
        return check_gst_itc_reconciliation(
            books=book_rows,
            gstr2b=[
                {
                    "gstin": "29AABCS1234E1ZP",
                    "vendor_name": "Slab Vendor",
                    "invoice_no": "INV-PERM-1",
                    "date": "2026-04-05",
                    "doc_type": "invoice",
                    "itcavl": "Y",
                    "taxable_value": "17000.00",
                    "igst": "2610.00",
                    "cgst": "0.00",
                    "sgst": "0.00",
                    "cess": "0.00",
                    "total_tax": "2610.00",
                    "invoice_value": "19610.00",
                    "itms": items,
                    "currency": "INR",
                    "is_rcm": False,
                    "_source_file": "gstr2b.json",
                    "_source_row": "b2b[0].inv[0]",
                }
            ],
        )

    res_a = _run(books_base, gstr_items_a)
    res_b = _run(books_shuffled, gstr_items_b)
    assert res_a["findings"] == res_b["findings"] == []
    assert res_a["input_summary"] == res_b["input_summary"]


def _with_hypothesis_or_deterministic(
    strategy_builder: Callable[[Any], Any],
    runner: Callable[..., None],
    fallback_cases: list[tuple[Any, ...]],
) -> None:
    if _HYP is not None and _HYP_ST is not None:
        wrapped = _HYP.settings(max_examples=60, deadline=None, derandomize=True)(
            _HYP.given(strategy_builder(_HYP_ST))(runner)
        )
        wrapped()
        return
    for args in fallback_cases:
        runner(*args)


def _verify_controller_cost_and_flux(
    case: tuple[int, int, int, int, int, int],
) -> None:
    prior_assets, assets, prior_expense, expense, offset, threshold = case
    net_rows: list[dict[str, Any]] = []
    prior_net_rows: list[dict[str, Any]] = []
    split_rows: list[dict[str, Any]] = []
    prior_split_rows: list[dict[str, Any]] = []
    embedded_rows: list[dict[str, Any]] = []
    expected_flux: dict[str, Decimal] = {}
    for name, account_type, before, after in (
        ("Computer Equipment", "asset", prior_assets, assets),
        ("Operating Expense", "expense", prior_expense, expense),
    ):
        account = {"account_name": name, "account_type": account_type}
        reversal = offset if account_type == "asset" else offset // 2
        net_rows.append({**account, "debit": after})
        prior_net_rows.append({**account, "debit": before})
        split_rows.extend([{**account, "credit": reversal}, {**account, "debit": after + reversal}])
        prior_split_rows.extend([{**account, "debit": before + reversal}, {**account, "credit": reversal}])
        embedded_rows.extend([
            {**account, "debit": after + reversal, "opening_debit": before + reversal},
            {**account, "credit": reversal, "opening_credit": reversal},
        ])
        difference = abs(after - before)
        if difference >= 1 and difference * 100 >= 25 * before:
            expected_flux[name] = Decimal(difference)

    asset_delta = assets - prior_assets
    exact_jump = 100 * (
        Fraction(assets, assets + expense) - Fraction(prior_assets, prior_assets + prior_expense)
    )
    expected_cost = [Decimal(asset_delta)] if asset_delta >= 1 and exact_jump >= threshold else []
    for current, prior in (
        (net_rows, prior_net_rows),
        (split_rows, prior_net_rows),
        (net_rows, prior_split_rows),
        (split_rows, prior_split_rows),
        (embedded_rows, None),
    ):
        result = check_controller_audit(
            current, prior_trial_balance=prior, default_currency="INR",
            capex_jump_pct=Decimal(threshold), flux_pct=Decimal("25"), flux_min_amount=Decimal("1"),
        )
        findings = result["findings"]
        assert [Decimal(f["excess_amount"]) for f in findings if f["kind"] == "capex_opex_ratio_jump"] == expected_cost
        assert {
            f["account_name"]: Decimal(f["excess_amount"])
            for f in findings if f["kind"] == "account_flux_variance_outlier"
        } == expected_flux


def _verify_trial_balance_book_conservation(case: tuple[int, int, int]) -> None:
    first_error, second_error, tolerance_cents = case
    differences = {
        ("company-1", "book-a"): first_error,
        ("company-1", "book-b"): second_error,
        ("company-2", "book-a"): -(first_error + second_error),
    }
    trial: list[dict[str, Any]] = []
    expected = {}
    total_cents = 0
    for location, ((entity, book), difference) in enumerate(differences.items(), start=1):
        debit_cents = abs(difference) + 100
        total_cents += debit_cents
        trial.append({
            "entity_id": entity, "book_id": book, "account_name": "Control",
            "debit": Decimal(debit_cents) / 100, "credit": Decimal(debit_cents - difference) / 100,
            "_source_file": "trial.csv", "_source_row": location,
        })
        if abs(difference) > tolerance_cents:
            expected[entity, book] = (Decimal(difference) / 100, Decimal(abs(difference)) / 100, location)
    # An explicit zero closing balance must override a populated fallback amount.
    trial.append({
        "entity_id": "company-3", "book_id": "book-a", "account_name": "Zero control",
        "closing_debit": 0, "closing_credit": 0, "balance": -25000,
    })
    for rows in (trial, list(reversed(trial))):
        result = check_controller_audit(rows, tolerance=Decimal(tolerance_cents) / 100, default_currency="INR")
        summary = result["input_summary"]
        assert Decimal(summary["total_debit"]) == Decimal(summary["total_credit"]) == Decimal(total_cents) / 100
        actual = {
            (f["entity"], f["book"]): (
                Decimal(f["balance_difference"]), Decimal(f["excess_amount"]), f["citations"][0]["row"],
            )
            for f in result["findings"] if f["kind"] == "trial_balance_out_of_balance"
        }
        assert actual == expected


def _verify_fpa_price_volume_bridge(case: tuple[int, int, int, int]) -> None:
    budget_cents, actual_cents, budget_qty, actual_qty = case
    result = check_fpa_and_marketplace(
        budget=[{"account_name": "Widgets", "amount": Decimal(budget_cents) / 100, "qty": budget_qty}],
        actual=[{"account_name": "Widgets", "amount": Decimal(actual_cents) / 100, "qty": actual_qty}],
        variance_pct=Decimal("0"), min_variance_amount=Decimal("0"), default_currency="INR",
    )
    difference = actual_cents - budget_cents
    if not difference:
        assert result["findings"] == []
        return
    finding, = result["findings"]
    bridge = re.search(r"\[Volume var: (-?[\d.]+), Price var: (-?[\d.]+)\]", finding["calculation"])
    assert bridge is not None
    exact_volume = Fraction(budget_cents * (actual_qty - budget_qty), budget_qty)
    volume_cents = int(abs(exact_volume) + Fraction(1, 2))
    if exact_volume < 0:
        volume_cents = -volume_cents
    assert tuple(Decimal(value) * 100 for value in bridge.groups()) == (Decimal(volume_cents), Decimal(difference - volume_cents))
    assert Decimal(finding["excess_amount"]) * 100 == abs(difference)


def _verify_marketplace_settlement_conservation(case: tuple[int, int, int, int, int, int]) -> None:
    first_payout, second_net, refund, fee, shortfall, tolerance = (Decimal(cents) / 100 for cents in case)
    first_net = first_payout + shortfall
    second_payout = second_net + shortfall
    part = first_net / 2
    orders = [
        {"settlement_batch_id": "B1", "gmv": first_net - part + refund + fee, "returns": refund, "fee": fee,
         "_source_file": "orders.csv", "_source_row": 1},
        {"settlement_batch_id": "B1", "gmv": part, "_source_file": "orders.csv", "_source_row": 2},
        {"settlement_batch_id": "B2", "gmv": second_net, "_source_file": "orders.csv", "_source_row": 3},
    ]
    settlements = [
        {"batch_id": "B1", "payout_id": "P1", "net_settlement": first_payout, "_source_file": "bank.csv", "_source_row": 1},
        {"batch_id": "B2", "payout_id": "P2", "net_settlement": second_payout, "_source_file": "bank.csv", "_source_row": 2},
    ]
    expected = [
        ("B1", "marketplace_settlement_leakage", first_net, first_payout, shortfall, {("orders.csv", 1), ("orders.csv", 2), ("bank.csv", 1)}),
        ("B2", "marketplace_settlement_overage", second_net, second_payout, shortfall, {("orders.csv", 3), ("bank.csv", 2)}),
    ] if shortfall > tolerance else []
    for ordered, paid in ((orders, settlements), (orders[::-1], settlements[::-1])):
        result = check_fpa_and_marketplace(
            marketplace_orders=ordered, marketplace_settlements=paid, tolerance=tolerance, default_currency="INR",
        )
        assert not result["coverage_limitations"]
        assert [
            (f["batch_id"], f["kind"], Decimal(f["expected_net"]), Decimal(f["actual_settled"]),
             Decimal(f["excess_amount"]), {(c["file"], c["row"]) for c in f["citations"]})
            for f in result["findings"]
        ] == expected


def _verify_deferred_revenue_cutoff(case: tuple[int, int, int, int, int]) -> None:
    days, cutoff_offset, billed_cents, recognized_cents, tolerance_cents = case
    start = date(2024, 2, 28)
    cutoff = start + timedelta(days=cutoff_offset)
    elapsed = sum(start + timedelta(days=offset) <= cutoff for offset in range(days))
    earned_cents = int(Fraction(billed_cents * elapsed, days) + Fraction(1, 2))
    difference = recognized_cents - earned_cents
    result = check_fpa_and_marketplace(
        contracts=[{
            "contract_id": "Service", "start_date": start.isoformat(),
            "end_date": (start + timedelta(days=days - 1)).isoformat(),
            "billed_amount": Decimal(billed_cents) / 100,
            "recognized_revenue": Decimal(recognized_cents) / 100,
        }],
        as_of_date=cutoff.isoformat(), tolerance=Decimal(tolerance_cents) / 100, default_currency="INR",
    )
    assert not result["coverage_limitations"]
    if difference <= tolerance_cents:
        assert not result["findings"]
    else:
        finding, = result["findings"]
        assert finding["kind"] == "deferred_revenue_cutoff_violation"
        assert Decimal(finding["excess_amount"]) * 100 == difference
        assert f"{elapsed}/{days}d" in finding["calculation"]
        assert f"recognized {Decimal(recognized_cents) / 100:.2f}" in finding["calculation"]
        assert f"earned {Decimal(earned_cents) / 100:.2f}" in finding["calculation"]


class TestMathPropertiesAndUpgrades(unittest.TestCase):
    def test_money_sign_and_rounding_preserve_exact_minor_units(self) -> None:
        # Neither applying an accounting sign nor constructing a rounded amount
        # should use the ambient precision to discard significant digits.
        for precision in (6, 28):
            with localcontext() as ctx:
                ctx.prec = precision
                for amount in ("1000000.05", "123456789012345678901234567.89"):
                    for signed in (f"({amount})", f"{amount}-", f"INR ({amount})"):
                        self.assertEqual(parse_decimal(signed), Decimal("-" + amount))
                for currency, places in (("JPY", 0), ("INR", 2), ("KWD", 3)):
                    scale = 10 ** places
                    for sign in (-1, 1):
                        for residual in (4, 5, 6):
                            units = 10**29 + 15
                            numerator = sign * (units * 10 + residual)
                            exact = Fraction(numerator, 10 * scale)
                            expected = Fraction(sign * (units + int(residual >= 5)), scale)
                            decimal = Decimal(f"{numerator}E-{places + 1}")
                            for value in (exact, decimal):
                                result = quantize_money(value, currency)
                                self.assertEqual(Fraction(result), expected)
                                self.assertEqual(result.as_tuple().exponent, -places)
                self.assertEqual(ctx.prec, precision)

    def test_property_purchase_tiers_preserve_quantity_and_value(self) -> None:
        def verify(case: tuple[int, int, int, int]) -> None:
            base_qty, shift, first_price, rate_increment = case
            price_two = first_price + rate_increment
            ordered = base_qty + shift
            orders = [
                {"po_id": "PO", "item_code": "SKU", "po_line_id": line, "unit_price": price, "qty": ordered}
                for line, price in (("L1", first_price), ("L2", price_two))
            ]
            receipts = [
                {"po_id": "PO", "item_code": "SKU", "po_line_id": line, "received_qty": ordered}
                for line in ("L1", "L2")
            ]
            invoices = [
                {**order, "invoice_id": "INV", "qty": qty, "line_total": qty * price}
                for order, qty, price in (
                    (orders[0], ordered - shift, first_price), (orders[1], ordered + shift, price_two),
                )
            ]
            result = check_amount_qty_rate(
                invoices, po_lines=orders[::-1], goods_receipts=receipts[::-1],
                flag_underbilled_delivery=True, default_currency="INR",
            )
            assert not result["coverage_limitations"]
            assert {(f["kind"], f["po_line_id"], Decimal(f["excess_amount"])) for f in result["findings"]} == {
                ("quantity_overbilling_vs_delivery", "L2", Decimal(shift * price_two)),
                ("quantity_overbilling_vs_po", "L2", Decimal(shift * price_two)),
                ("unbilled_delivered_quantity", "L1", Decimal(shift * first_price)),
            }

        rng = random.Random(20261206)
        fallback = [(tuple(rng.randint(1, 500) for _ in range(4)),) for _ in range(60)]
        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(*(st.integers(1, 500) for _ in range(4))),
            verify, fallback,
        )

    def test_property_deferred_revenue_cutoff_at_reporting_precision(self) -> None:
        for edge in (
            (2, 0, 1, 1, 0), (3, 1, 1, 1, 0),
            (1, -1, 100, 100, 0), (1, 0, 100, 100, 0), (2, 3, 100, 100, 0),
            (2, 0, 100, 55, 5), (2, 0, 100, 56, 5),
        ):
            _verify_deferred_revenue_cutoff(edge)
        rng = random.Random(20261205)
        fallback = [((rng.randint(1, 120), rng.randint(-4, 125), rng.randint(0, 10000),
                      rng.randint(0, 12000), rng.randint(0, 500)),) for _ in range(60)]
        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(st.integers(1, 120), st.integers(-4, 125), st.integers(0, 10000),
                                 st.integers(0, 12000), st.integers(0, 500)),
            _verify_deferred_revenue_cutoff, fallback,
        )

    def test_property_fpa_price_and_volume_conserve_the_signed_variance(self) -> None:
        for edge in ((101, 202, 2, 3), (1, 2, 28, 42), (1, 0, 28, 14)):
            _verify_fpa_price_volume_bridge(edge)
        rng = random.Random(20261203)
        fallback = [((rng.randint(-10000, 10000), rng.randint(-10000, 10000),
                      rng.randint(1, 100), rng.randint(1, 100)),) for _ in range(60)]
        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(st.integers(-10000, 10000), st.integers(-10000, 10000),
                                 st.integers(1, 100), st.integers(1, 100)),
            _verify_fpa_price_volume_bridge, fallback,
        )

    def test_property_marketplace_payout_differences_conserve_each_batch(self) -> None:
        for edge in ((50000, 100000, 2000, 3000, 50000, 100), (100, 100, 0, 0, 1, 1)):
            _verify_marketplace_settlement_conservation(edge)
        rng = random.Random(20261204)
        fallback = [((rng.randint(0, 100000), rng.randint(0, 100000), rng.randint(0, 1000),
                      rng.randint(0, 1000), rng.randint(0, 10000), rng.randint(0, 1000)),) for _ in range(60)]
        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(st.integers(0, 100000), st.integers(0, 100000), st.integers(0, 1000),
                                 st.integers(0, 1000), st.integers(0, 10000), st.integers(0, 1000)),
            _verify_marketplace_settlement_conservation, fallback,
        )

    def test_property_controller_cost_and_flux_survive_row_splits(self) -> None:
        for edge in (
            (50000, 50000, 100000, 100000, 100000, 10),
            (50000, 150000, 100000, 100000, 100000, 10),
            (1, 111, 10, 989, 83, 1),
        ):
            _verify_controller_cost_and_flux(edge)
        rng = random.Random(20261201)
        fallback = [(
            (rng.randint(1, 200_000), rng.randint(1, 200_000), rng.randint(1, 200_000),
             rng.randint(1, 200_000), rng.randint(1, 200_000), rng.randint(0, 75)),
        ) for _ in range(60)]
        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(*(st.integers(1, 200_000) for _ in range(5)), st.integers(0, 75)),
            _verify_controller_cost_and_flux, fallback,
        )

    def test_property_trial_balance_conserves_signed_differences_by_book(self) -> None:
        for edge in ((100000, -100000, 100), (100, -100, 100), (0, 0, 0)):
            _verify_trial_balance_book_conservation(edge)
        rng = random.Random(20261202)
        fallback = [((rng.randint(-100000, 100000), rng.randint(-100000, 100000), rng.randint(0, 1000)),) for _ in range(60)]
        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(st.integers(-100000, 100000), st.integers(-100000, 100000), st.integers(0, 1000)),
            _verify_trial_balance_book_conservation, fallback,
        )

    def test_property_decimal_roundtrip_and_indian_formatting(self) -> None:
        rng = random.Random(20261124)
        fallback = [(rng.randint(1, 50_000_000), rng.choice((False, True))) for _ in range(60)]
        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(st.integers(min_value=1, max_value=999_999_999), st.booleans()),
            lambda pair: _verify_decimal_roundtrip_law(pair[0], pair[1]),
            [((c, n),) for c, n in fallback],
        )

    def test_property_fx_rounds_once_and_reporting_preserves_the_amount(self) -> None:
        def verify(source_units: int) -> None:
            source = Decimal(source_units).scaleb(-5)
            exact = Fraction(source_units, 100_000)
            for currency, digits in (("JPY", 0), ("INR", 2), ("KWD", 3), ("CLF", 4)):
                scale = 10**digits
                magnitude = (abs(exact) * scale + Fraction(1, 2)) // 1
                expected = Fraction(-magnitude if source_units < 0 else magnitude, scale)
                assert Fraction(quantize_money(exact, currency)) == expected
                assert Fraction(quantize_money(source, currency)) == expected
                assert parse_decimal(f"{currency} {fmt_report_amount(source, currency, grouped=True)}") == source

        for units in (0, 5, -50, 500, -50_000):
            verify(units)
        rng = random.Random(20261126)
        _with_hypothesis_or_deterministic(
            lambda st: st.integers(-10**12, 10**12),
            verify,
            [(rng.randint(-10**12, 10**12),) for _ in range(60)],
        )

    def test_property_split_payment_credit_note_conservation(self) -> None:
        rng = random.Random(20261125)
        fallback = [
            (rng.randint(500, 10_000_000), rng.randint(0, 5000), rng.randint(1000, 9000))
            for _ in range(50)
        ]
        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(
                st.integers(min_value=500, max_value=10_000_000),
                st.integers(min_value=0, max_value=5000),
                st.integers(min_value=1000, max_value=9000),
            ),
            lambda tup: _verify_split_payment_credit_conservation(tup[0], tup[1], tup[2]),
            [(tup,) for tup in fallback],
        )

    def test_property_cashflow_week_conservation(self) -> None:
        def verify(sample: tuple[int, int, list[tuple[bool, int, int]]]) -> None:
            for currency, digits in (("JPY", 0), ("INR", 2), ("KWD", 3), ("CLF", 4)):
                _verify_cashflow_conservation_law(*sample, currency, digits)

        rng = random.Random(20261126)
        fallback: list[tuple[tuple[int, int, list[tuple[bool, int, int]]],]] = []
        for _ in range(40):
            items = [
                (rng.choice((True, False)), rng.randint(-5, 80), rng.randint(100, 500_000))
                for _ in range(rng.randint(1, 10))
            ]
            fallback.append(((rng.randint(0, 5_000_000), rng.randint(4, 16), items),))

        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(
                st.integers(min_value=0, max_value=5_000_000),
                st.integers(min_value=4, max_value=16),
                st.lists(
                    st.tuples(
                        st.booleans(),
                        st.integers(min_value=-5, max_value=80),
                        st.integers(min_value=100, max_value=500_000),
                    ),
                    min_size=1,
                    max_size=12,
                ),
            ),
            verify,
            fallback,
        )

    def test_property_gst_multiline_permutation_invariance(self) -> None:
        for seed in range(20):
            _verify_gst_permutation_invariance(202600 + seed)

    def test_benford_per_digit_z_score_and_significant_digits(self) -> None:
        self.assertEqual(_benford_z_score(Decimal("30"), Decimal("0.30103"), Decimal("100")), Decimal("0"))
        z_spike = _benford_z_score(Decimal("80"), Decimal("0.07918"), Decimal("120"))
        self.assertGreater(z_spike, Decimal("10"))

        # F1D population (N=120, spanning >= 2 orders of magnitude) with strong digit-5 manipulation
        f1_pays = [
            {
                "payment_id": f"Z1-{i}",
                "vendor_id": f"V{i}",
                "vendor_name": f"Vendor {i} Ltd",
                "po_id": f"PO-{i}",
                "date": "2026-04-05",
                "amount": f"{51234 + i * 73}.{i % 90 + 10:02d}",
                "currency": "INR",
                "_source_file": "pay.csv",
                "_source_row": i + 2,
            }
            for i in range(95)
        ] + [
            {
                "payment_id": f"Z1-TAIL-{i}",
                "vendor_id": f"VT{i}",
                "vendor_name": f"Base Vendor {i}",
                "po_id": f"PO-T{i}",
                "date": "2026-04-06",
                "amount": f"{12 + (i if i < 8 else (i % 7 + 2) * 10)}.50",
                "currency": "INR",
                "_source_file": "pay.csv",
                "_source_row": 200 + i,
            }
            for i in range(25)
        ]
        f1_res = check_forensic_red_flags(payments=f1_pays, default_currency="INR")
        f1_finding = next(f for f in f1_res["findings"] if f["kind"] == "benford_first_digit_anomaly")
        self.assertGreater(Decimal(f1_finding["peak_z_score"]), Decimal("2.576"))
        self.assertIn(5, f1_finding["significant_digits"])
        self.assertIn("peak Z=", f1_finding["calculation"])

        # F2D population (N=360) with strong '49' threshold cluster
        f2_pays = [
            {
                "payment_id": f"Z2-49-{i}",
                "vendor_id": f"VF{i}",
                "vendor_name": f"Cluster Vendor {i}",
                "po_id": f"PO-C{i}",
                "date": "2026-04-10",
                "amount": f"{49123 + (i % 70) * 11}.25",
                "currency": "INR",
                "_source_file": "pay2.csv",
                "_source_row": i + 2,
            }
            for i in range(180)
        ] + [
            {
                "payment_id": f"Z2-BASE-{i}",
                "vendor_id": f"VB{i}",
                "vendor_name": f"Other Vendor {i}",
                "po_id": f"PO-B{i}",
                "date": "2026-04-11",
                "amount": f"{(10 + (i % 80)) * (10 if i % 2 else 1) + (i % 9)}.35",
                "currency": "INR",
                "_source_file": "pay2.csv",
                "_source_row": 200 + i,
            }
            for i in range(180)
        ]
        f2_res = check_forensic_red_flags(payments=f2_pays, default_currency="INR")
        f2_finding = next(f for f in f2_res["findings"] if f["kind"] == "benford_first_two_digits_anomaly")
        self.assertGreater(Decimal(f2_finding["peak_z_score"]), Decimal("2.576"))
        self.assertIn(49, f2_finding["significant_two_digits"])

    def test_multihop_circular_fund_flow_ring_and_acyclic_control(self) -> None:
        ring_pays = [
            {
                "payment_id": "RING-1",
                "source_party": "Alpha Holdings Pvt Ltd",
                "vendor_name": "Beta Trading Co",
                "date": "2026-05-01",
                "amount": "1000000.00",
                "currency": "INR",
                "_source_file": "transfers.csv",
                "_source_row": 2,
            },
            {
                "payment_id": "RING-2",
                "source_party": "Beta Trading Co",
                "vendor_name": "Gamma Logistics LLP",
                "date": "2026-05-04",
                "amount": "950000.00",
                "currency": "INR",
                "_source_file": "transfers.csv",
                "_source_row": 3,
            },
            {
                "payment_id": "RING-3",
                "source_party": "Gamma Logistics LLP",
                "vendor_name": "Alpha Holdings Pvt Ltd",
                "date": "2026-05-08",
                "amount": "920000.00",
                "currency": "INR",
                "_source_file": "transfers.csv",
                "_source_row": 4,
            },
            # Acyclic chain must NOT emit a ring
            {
                "payment_id": "LIN-1",
                "source_party": "Delta Steel",
                "vendor_name": "Epsilon Fabrication",
                "date": "2026-05-02",
                "amount": "400000.00",
                "currency": "INR",
                "_source_file": "transfers.csv",
                "_source_row": 5,
            },
            {
                "payment_id": "LIN-2",
                "source_party": "Epsilon Fabrication",
                "vendor_name": "Zeta Distributors",
                "date": "2026-05-05",
                "amount": "390000.00",
                "currency": "INR",
                "_source_file": "transfers.csv",
                "_source_row": 6,
            },
        ]
        res = check_forensic_red_flags(payments=ring_pays, default_currency="INR")
        rings = [f for f in res["findings"] if f["kind"] == "circular_fund_flow_ring"]
        self.assertEqual(len(rings), 1)
        self.assertEqual(rings[0]["hop_count"], 3)
        self.assertEqual(rings[0]["excess_amount"], "920000.00")
        self.assertEqual(len(rings[0]["citations"]), 3)

    def test_robust_median_mad_spend_spike_catches_outlier_masked_spike(self) -> None:
        # Month 3 had a huge one-off outlier (500,000), inflating the mean (108,100) above Month 6 (65,000).
        # Median (10,200) + MAD (300) still flags Month 6 via Modified Z-score (>= 3.5).
        txns = [
            {"record_id": "M1", "vendor_id": "V1", "vendor_name": "Robust Vendor", "date": "2026-01-10", "amount": "9800.00", "currency": "INR", "_source_file": "t.csv", "_source_row": 2},
            {"record_id": "M2", "vendor_id": "V1", "vendor_name": "Robust Vendor", "date": "2026-02-10", "amount": "10000.00", "currency": "INR", "_source_file": "t.csv", "_source_row": 3},
            {"record_id": "M3", "vendor_id": "V1", "vendor_name": "Robust Vendor", "date": "2026-03-10", "amount": "500000.00", "currency": "INR", "_source_file": "t.csv", "_source_row": 4},
            {"record_id": "M4", "vendor_id": "V1", "vendor_name": "Robust Vendor", "date": "2026-04-10", "amount": "10200.00", "currency": "INR", "_source_file": "t.csv", "_source_row": 5},
            {"record_id": "M5", "vendor_id": "V1", "vendor_name": "Robust Vendor", "date": "2026-05-10", "amount": "10500.00", "currency": "INR", "_source_file": "t.csv", "_source_row": 6},
            {"record_id": "M6", "vendor_id": "V1", "vendor_name": "Robust Vendor", "date": "2026-06-10", "amount": "65000.00", "currency": "INR", "_source_file": "t.csv", "_source_row": 7},
        ]
        res = check_finance_ops_summary(transactions=txns, default_currency="INR")
        m6_spikes = [f for f in res["findings"] if f["kind"] == "vendor_spend_spike" and f["month"] == "2026-06"]
        self.assertEqual(len(m6_spikes), 1)
        self.assertEqual(m6_spikes[0]["prior_median"], "10200.00")
        self.assertGreater(Decimal(m6_spikes[0]["modified_z_score"]), Decimal("3.5"))
        self.assertIn("median", m6_spikes[0]["calculation"])

    def test_frozen_statutory_cutoffs_msme_and_gst_rule37(self) -> None:
        # Day 180 vs Day 181 boundary under Rule 37 (no reversal at Day 180, reversal risk at Day 181)
        books = [
            {"invoice_no": "R37-180", "supplier_gstin": "29AABCS1234E1ZP", "vendor_name": "Sup Co", "date": "2025-10-03", "taxable_value": "10000", "igst": "1800", "currency": "INR", "_source_file": "b.csv", "_source_row": 2},
            {"invoice_no": "R37-181", "supplier_gstin": "29AABCS1234E1ZP", "vendor_name": "Sup Co", "date": "2025-10-02", "taxable_value": "10000", "igst": "1800", "currency": "INR", "_source_file": "b.csv", "_source_row": 3},
        ]
        g2b = [
            {
                "gstin": "29AABCS1234E1ZP",
                "vendor_name": "Sup Co",
                "invoice_no": inv,
                "date": dt_s,
                "doc_type": "invoice",
                "itcavl": "Y",
                "taxable_value": "10000",
                "igst": "1800",
                "cgst": "0",
                "sgst": "0",
                "cess": "0",
                "total_tax": "1800",
                "invoice_value": "11800",
                "currency": "INR",
                "is_rcm": False,
                "_source_file": "g.json",
                "_source_row": f"b2b[0].inv[{idx}]",
            }
            for idx, (inv, dt_s) in enumerate((("R37-180", "2025-10-03"), ("R37-181", "2025-10-02")))
        ]

        def _check_on(ref_iso: str) -> None:
            res = check_gst_itc_reconciliation(books=books, gstr2b=g2b, payments=[], as_of_date=ref_iso)
            r37_invs = {f["invoice_no"] for f in res["findings"] if f["kind"] == "gst_rule37_unpaid_180d_itc_risk"}
            self.assertEqual(r37_invs, {"R37-181"})

        if _TIME_MACHINE is not None:
            with _TIME_MACHINE.travel("2026-04-01"):
                _check_on("2026-04-01")
                msme_res = check_finance_ops_summary(
                    transactions=[],
                    open_invoices=[
                        {
                            "invoice_id": "MSME-YR",
                            "vendor_name": "Tiny Parts Micro",
                            "doc_type": "payable",
                            "msme_category": "micro",
                            "date": "2026-02-14",
                            "amount": "50000",
                            "currency": "INR",
                            "_source_file": "ap.csv",
                            "_source_row": 2,
                        }
                    ],
                    as_of_date=date.today().isoformat(),
                    ageing_basis="invoice_date",
                    overdue_alert_days=45,
                    default_currency="INR",
                )
                self.assertEqual(len(msme_res["findings"]), 1)
        else:
            _check_on("2026-04-01")

    def test_circular_imports_and_hotspots_tooling(self) -> None:
        live_cycles = check_circular_imports.find_import_cycles(REPO_ROOT)
        self.assertTrue(live_cycles["passed"], live_cycles)
        self.assertGreaterEqual(live_cycles["modules_scanned"], 25)

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            sdir = tpath / "scripts"
            sdir.mkdir()
            (sdir / "mod_a.py").write_text("import mod_b\n", encoding="utf-8")
            (sdir / "mod_b.py").write_text("import mod_a\n", encoding="utf-8")
            (sdir / "tc_a.py").write_text("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import tc_b\n", encoding="utf-8")
            (sdir / "tc_b.py").write_text("import tc_a\n", encoding="utf-8")
            syn_res = check_circular_imports.find_import_cycles(tpath, roots=("scripts",))
            self.assertFalse(syn_res["passed"])
            self.assertEqual(syn_res["cycle_count"], 1)
            self.assertEqual(syn_res["cycles"], [["mod_a", "mod_b", "mod_a"]])

        sample_paths = ["finmath.py", "triage.py", "case_manager.py", "verify_checks.py", "review_report.py", "map_table.py"]
        history = ["commit:example"] + [f"{i}\t1\tscripts/{name}" for i, name in enumerate(sample_paths, 1)]
        with patch.object(report_code_hotspots, "_run_git_log", return_value=history):
            hot = report_code_hotspots.build_report(REPO_ROOT, days=90, limit=5)
        self.assertEqual(len(hot["hotspots"]), 5)
        self.assertEqual(hot["total_files"], 6)
        self.assertGreater(hot["hotspots"][0]["score"], 0)

    def test_math_audit_keeps_candidates_advisory_and_propagates_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checks = root / "scripts" / "checks"
            checks.mkdir(parents=True)
            source = checks / "sample.py"
            source.write_text(
                'fmt_money(amount)\nquantize_money(amount)\nquantize_money(amount, "KWD")\n'
                'quantize_money(value=amount, currency="JPY")\nfmt_report_amount(amount, "KWD")\n',
                encoding="utf-8",
            )
            self.assertEqual(run_math_audit.find_fixed_precision_calls(root), {
                source.relative_to(root): [(1, "fmt_money"), (2, "quantize_money")],
            })
            with patch.object(run_math_audit, "ROOT", root), patch("builtins.print"), patch.object(
                subprocess, "run",
            ) as run:
                run.return_value.returncode = 0
                self.assertEqual(run_math_audit.main(["--quick"]), 0)
                self.assertEqual(run.call_count, 2)
                run.reset_mock()
                run.return_value.returncode = 1
                self.assertEqual(run_math_audit.main([]), 1)
                self.assertEqual(run.call_count, 3)

    def test_gst_rule37_currency_isolation_and_half_up_rounding(self) -> None:
        books_cur = [
            {
                "invoice_no": "INV-USD-R37",
                "supplier_gstin": "29AABCS1234E1ZP",
                "vendor_name": "Cross Currency Vendor",
                "date": "2026-01-01",
                "taxable_value": "1000.00",
                "igst": "180.00",
                "cgst": "0.00",
                "sgst": "0.00",
                "invoice_value": "1180.00",
                "currency": "INR",
                "_source_file": "b.csv",
                "_source_row": 2,
            }
        ]
        g2b_cur = [dict(books_cur[0], doc_type="invoice", itcavl="Y", _source_file="g.json", _source_row="b2b[0]")]
        pays_usd = [
            {
                "payment_id": "PAY-USD-1",
                "supplier_gstin": "29AABCS1234E1ZP",
                "vendor_name": "Cross Currency Vendor",
                "invoice_ref": "INV-USD-R37",
                "date": "2026-01-10",
                "amount": "1180.00",
                "currency": "USD",
                "_source_file": "p.csv",
                "_source_row": 2,
            }
        ]
        res_cur = check_gst_itc_reconciliation(books_cur, g2b_cur, payments=pays_usd, as_of_date="2026-09-01")
        r37_cur = [f for f in res_cur["findings"] if f["kind"] == "gst_rule37_unpaid_180d_itc_risk"]
        self.assertEqual(len(r37_cur), 1)
        self.assertEqual(r37_cur[0]["excess_amount"], "180.00")

        look_agg: list[dict[str, Any]] = []
        agg_rows = _aggregate_multiline_rows(
            [
                _normalize_gst_row(
                    {"invoice_no": "INV-MIX", "supplier_gstin": "29AABCS1234E1ZP", "taxable_value": "100", "igst": "18", "currency": "INR"},
                    "INR",
                ),
                _normalize_gst_row(
                    {"invoice_no": "INV-MIX", "supplier_gstin": "29AABCS1234E1ZP", "taxable_value": "100", "igst": "18", "currency": "USD"},
                    "INR",
                ),
            ],
            "purchase_register",
            look_agg,
        )
        self.assertEqual(sorted(r["currency"] for r in agg_rows), ["INR", "USD"])

        # Half-paisa 100.05 * 0.5 = 50.025 -> canonical ROUND_HALF_UP 50.03
        books_hp = [
            {
                "invoice_no": "INV-HP-1",
                "supplier_gstin": "29AABCS1234E1ZP",
                "vendor_name": "HalfPaisa Vendor",
                "date": "2026-01-01",
                "taxable_value": "899.95",
                "igst": "100.05",
                "cgst": "0.00",
                "sgst": "0.00",
                "invoice_value": "1000.00",
                "currency": "INR",
                "_source_file": "b.csv",
                "_source_row": 2,
            }
        ]
        g2b_hp = [dict(books_hp[0], doc_type="invoice", itcavl="Y", _source_file="g.json", _source_row="b2b[0]")]
        pays_hp = [
            {
                "payment_id": "PAY-HP-1",
                "supplier_gstin": "29AABCS1234E1ZP",
                "vendor_name": "HalfPaisa Vendor",
                "invoice_ref": "INV-HP-1",
                "date": "2026-01-10",
                "amount": "500.00",
                "currency": "INR",
                "_source_file": "p.csv",
                "_source_row": 2,
            }
        ]
        res_hp = check_gst_itc_reconciliation(books_hp, g2b_hp, payments=pays_hp, as_of_date="2026-09-01")
        r37_hp = [f for f in res_hp["findings"] if f["kind"] == "gst_rule37_unpaid_180d_itc_risk"]
        self.assertEqual(len(r37_hp), 1)
        self.assertEqual(r37_hp[0]["excess_amount"], "50.03")

    def test_matching_unreferenced_credit_note_and_reversal_permutation_invariance(self) -> None:
        inv_a = {
            "invoice_id": "INV-A",
            "invoice_no": "INV-A",
            "vendor_id": "V1",
            "vendor_name": "V1",
            "date": "2026-04-01",
            "amount": "1000.00",
            "currency": "INR",
            "_source_file": "i.csv",
            "_source_row": 2,
        }
        inv_b = {
            "invoice_id": "INV-B",
            "invoice_no": "INV-B",
            "vendor_id": "V1",
            "vendor_name": "V1",
            "date": "2026-04-01",
            "amount": "1000.00",
            "currency": "INR",
            "_source_file": "i.csv",
            "_source_row": 3,
        }
        cn_unref = {
            "invoice_id": "CN-1",
            "invoice_no": "CN-1",
            "vendor_id": "V1",
            "vendor_name": "V1",
            "date": "2026-04-05",
            "amount": "-1000.00",
            "record_type": "credit_note",
            "currency": "INR",
            "_source_file": "i.csv",
            "_source_row": 4,
        }
        pay_b = {
            "payment_id": "P-B",
            "vendor_id": "V1",
            "vendor_name": "V1",
            "invoice_ref": "INV-B",
            "date": "2026-04-10",
            "amount": "1000.00",
            "currency": "INR",
            "_source_file": "p.csv",
            "_source_row": 2,
        }
        res_ab = check_invoice_payment_matching([inv_a, inv_b, cn_unref], [pay_b])
        res_ba = check_invoice_payment_matching([inv_b, inv_a, cn_unref], [pay_b])
        self.assertEqual(res_ab["findings"], [])
        self.assertEqual(res_ba["findings"], [])

        pay_1 = {
            "payment_id": "P-1",
            "vendor_id": "V1",
            "vendor_name": "V1",
            "date": "2026-04-02",
            "amount": "500.00",
            "currency": "INR",
            "_source_file": "p.csv",
            "_source_row": 2,
        }
        pay_2 = {
            "payment_id": "P-2",
            "vendor_id": "V1",
            "vendor_name": "V1",
            "date": "2026-04-02",
            "amount": "500.00",
            "currency": "INR",
            "_source_file": "p.csv",
            "_source_row": 3,
        }
        rev_1 = {
            "payment_id": "REV-1",
            "vendor_id": "V1",
            "vendor_name": "V1",
            "date": "2026-04-03",
            "amount": "-500.00",
            "record_type": "reversal",
            "currency": "INR",
            "_source_file": "p.csv",
            "_source_row": 4,
        }
        inv_p = {
            "invoice_id": "INV-REV",
            "invoice_no": "INV-REV",
            "vendor_id": "V1",
            "vendor_name": "V1",
            "date": "2026-04-01",
            "amount": "500.00",
            "currency": "INR",
            "_source_file": "i.csv",
            "_source_row": 2,
        }
        r_p12 = check_invoice_payment_matching([inv_p], [pay_1, pay_2, rev_1])
        r_p21 = check_invoice_payment_matching([inv_p], [pay_2, pay_1, rev_1])
        self.assertEqual(r_p12["findings"], [])
        self.assertEqual(r_p21["findings"], [])
        self.assertEqual(r_p12["input_summary"], r_p21["input_summary"])

    def test_cfo_cashflow_no_midloop_rounding_drift_exact_oracle(self) -> None:
        anchor = date(2026, 6, 1)
        open_mid = [
            {
                "invoice_id": f"AR-{i}",
                "customer_name": "Cust",
                "ledger_side": "AR",
                "date": "2026-06-01",
                "due_date": "2026-06-05",
                "amount": "1.03",
                "currency": "INR",
                "_source_file": "o.csv",
                "_source_row": i + 1,
            }
            for i in range(1, 101)
        ] + [
            {
                "invoice_id": "AP-1",
                "vendor_name": "Vend",
                "ledger_side": "AP",
                "date": "2026-06-01",
                "due_date": "2026-06-05",
                "amount": "82.20",
                "currency": "INR",
                "_source_file": "o.csv",
                "_source_row": 102,
            }
        ]
        res_cfo = check_cfo_cashflow_forecast(
            [],
            open_invoices=open_mid,
            cash_balance="0.00",
            as_of_date="2026-06-01",
            horizon_weeks=1,
            default_currency="INR",
        )
        hc = res_cfo["input_summary"]["stress_scenarios"]["INR"]["ar_haircut_20pct"]
        self.assertEqual(hc["trough_closing_cash"], "0.20")
        self.assertFalse(hc["breaches_zero"])

        def _oracle_week_haircut(ar_cents: list[int], ap_cents: int) -> None:
            ar_rows = [
                {
                    "invoice_id": f"ORA-{idx}",
                    "customer_name": "Cust",
                    "ledger_side": "AR",
                    "date": anchor.isoformat(),
                    "due_date": (anchor + timedelta(days=2)).isoformat(),
                    "amount": fmt_money(Decimal(c) / Decimal("100")),
                    "currency": "INR",
                    "_source_file": "o.csv",
                    "_source_row": idx + 1,
                }
                for idx, c in enumerate(ar_cents, start=1)
            ] + [
                {
                    "invoice_id": "ORA-AP",
                    "vendor_name": "Vend",
                    "ledger_side": "AP",
                    "date": anchor.isoformat(),
                    "due_date": (anchor + timedelta(days=2)).isoformat(),
                    "amount": fmt_money(Decimal(ap_cents) / Decimal("100")),
                    "currency": "INR",
                    "_source_file": "o.csv",
                    "_source_row": len(ar_cents) + 2,
                }
            ]
            out = check_cfo_cashflow_forecast(
                [], open_invoices=ar_rows, cash_balance="0.00", as_of_date=anchor.isoformat(), horizon_weeks=1, default_currency="INR"
            )
            exact_in = quantize_money(sum((Decimal(c) / Decimal("100") for c in ar_cents), Decimal("0")) * Decimal("0.80"))
            exact_close = quantize_money(exact_in - (Decimal(ap_cents) / Decimal("100")))
            got_close = parse_decimal(out["input_summary"]["stress_scenarios"]["INR"]["ar_haircut_20pct"]["trough_closing_cash"], "close")
            self.assertEqual(got_close, exact_close)

        rng = random.Random(20261130)
        fallback = [( [rng.randint(100, 1500) for _ in range(rng.randint(2, 25))], rng.randint(500, 5000) ) for _ in range(25)]
        _with_hypothesis_or_deterministic(
            lambda st: st.tuples(
                st.lists(st.integers(min_value=100, max_value=1500), min_size=2, max_size=25),
                st.integers(min_value=500, max_value=5000),
            ),
            lambda pair: _oracle_week_haircut(pair[0], pair[1]),
            [(pair,) for pair in fallback],
        )

    def test_spend_spike_zero_mad_prior_outlier_not_masked(self) -> None:
        base_txns = [
            {"date": "2026-01-10", "vendor_id": "V1", "vendor_name": "FlatCo", "amount": "10000", "currency": "INR", "_source_file": "t.csv", "_source_row": 2},
            {"date": "2026-02-10", "vendor_id": "V1", "vendor_name": "FlatCo", "amount": "10000", "currency": "INR", "_source_file": "t.csv", "_source_row": 3},
            {"date": "2026-03-10", "vendor_id": "V1", "vendor_name": "FlatCo", "amount": "10000", "currency": "INR", "_source_file": "t.csv", "_source_row": 4},
            {"date": "2026-04-10", "vendor_id": "V1", "vendor_name": "FlatCo", "amount": "100000", "currency": "INR", "_source_file": "t.csv", "_source_row": 5},
        ]
        res_spike = check_finance_ops_summary(
            base_txns + [{"date": "2026-05-10", "vendor_id": "V1", "vendor_name": "FlatCo", "amount": "25000", "currency": "INR", "_source_file": "t.csv", "_source_row": 6}],
            default_currency="INR",
        )
        m5 = [f for f in res_spike["findings"] if f["kind"] == "vendor_spend_spike" and f["month"] == "2026-05"]
        self.assertEqual(len(m5), 1)
        self.assertEqual(m5[0]["excess_amount"], "15000.00")

        res_flat = check_finance_ops_summary(
            base_txns + [{"date": "2026-05-10", "vendor_id": "V1", "vendor_name": "FlatCo", "amount": "12000", "currency": "INR", "_source_file": "t.csv", "_source_row": 6}],
            default_currency="INR",
        )
        self.assertEqual([f for f in res_flat["findings"] if f["kind"] == "vendor_spend_spike" and f["month"] == "2026-05"], [])

    def test_discrepancies_mixed_currency_po_permutation_invariance(self) -> None:
        po_usd = {"po_id": "PO-1", "item_code": "IT-1", "qty": "1", "unit_price": "10", "currency": "USD", "_source_file": "p.csv", "_source_row": 2}
        po_inr = {"po_id": "PO-1", "item_code": "IT-1", "qty": "1", "unit_price": "800", "currency": "INR", "_source_file": "p.csv", "_source_row": 3}
        inv_l = [{"invoice_id": "INV-1", "po_id": "PO-1", "item_code": "IT-1", "qty": "2", "unit_price": "15", "tax_amount": "0", "line_total": "30", "currency": "USD", "_source_file": "l.csv", "_source_row": 2}]
        r1 = check_amount_qty_rate(inv_l, po_lines=[po_usd, po_inr])
        r2 = check_amount_qty_rate(inv_l, po_lines=[po_inr, po_usd])
        self.assertEqual([(f["kind"], f["calculation"]) for f in r1["findings"]], [(f["kind"], f["calculation"]) for f in r2["findings"]])
        self.assertEqual([f["kind"] for f in r1["findings"]], ["currency_mismatch"])

    def test_msme_day45_boundary_and_ageing_buckets_by_side(self) -> None:
        open_mixed = [
            {"invoice_id": "AR-1", "customer_name": "Buyer", "ledger_side": "AR", "date": "2026-04-01", "due_date": "2026-04-15", "amount": "1000.00", "currency": "INR", "_source_file": "o.csv", "_source_row": 2},
            {"invoice_id": "AP-1", "vendor_name": "Micro Supplier", "ledger_side": "AP", "msme_category": "micro", "date": "2026-04-01", "due_date": "2026-05-16", "amount": "2000.00", "currency": "INR", "_source_file": "o.csv", "_source_row": 3},
        ]
        # Exact Day 45 under invoice_date basis: still within 45-day Sec 43B(h) window (not overdue)
        res_45 = check_finance_ops_summary(
            [], open_invoices=open_mixed, as_of_date="2026-05-16", overdue_alert_days=45, ageing_basis="invoice_date", default_currency="INR"
        )
        self.assertEqual(res_45["findings"], [])
        self.assertEqual(res_45["input_summary"]["ageing_buckets_by_side"]["INR"]["AR"]["31_60"], "1000.00")
        self.assertEqual(res_45["input_summary"]["ageing_buckets_by_side"]["INR"]["AP"]["31_60"], "2000.00")
        self.assertIn("mixed_ar_ap_open_items", {c["kind"] for c in res_45["coverage_limitations"]})

        # Day 46 (> 45): flags both items
        res_46 = check_finance_ops_summary(
            [], open_invoices=open_mixed, as_of_date="2026-05-17", overdue_alert_days=45, ageing_basis="invoice_date", default_currency="INR"
        )
        self.assertEqual(len(res_46["findings"]), 2)
        self.assertTrue(all(f["days_overdue"] == 46 for f in res_46["findings"]))

    def test_no_bare_quantize_calls_in_scripts_ast(self) -> None:
        bare_calls: list[str] = []
        for py_path in sorted(SCRIPTS_DIR.rglob("*.py")):
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "quantize":
                    has_rounding = len(node.args) >= 2 or any(kw.arg == "rounding" for kw in node.keywords)
                    if not has_rounding:
                        bare_calls.append(f"{py_path.relative_to(REPO_ROOT)}:{node.lineno}")
        self.assertEqual(bare_calls, [], f"Bare .quantize() calls missing explicit rounding mode: {bare_calls}")

        with self.assertRaises(FinDataError):
            _excel_serial_to_iso("999999999999")

    def test_duplicates_credit_note_order_permutation_invariance(self) -> None:
        """Referenced credit notes must deterministically claim matching invoices before unreferenced ones."""
        i1 = {"record_id": "REC-1", "invoice_no": "INV-100", "vendor_name": "Vendor A", "amount": "5000.00", "currency": "INR", "date": "2026-04-01", "_source_file": "d.csv", "_source_row": 2}
        i2 = {"record_id": "REC-2", "invoice_no": "INV-200", "vendor_name": "Vendor A", "amount": "5000.00", "currency": "INR", "date": "2026-04-02", "_source_file": "d.csv", "_source_row": 3}
        cn_ref = {"record_id": "REC-3", "invoice_no": "CN-1", "invoice_ref": "INV-100", "record_type": "credit_note", "vendor_name": "Vendor A", "amount": "-5000.00", "currency": "INR", "date": "2026-04-05", "_source_file": "d.csv", "_source_row": 4}
        cn_unref = {"record_id": "REC-4", "invoice_no": "CN-999", "record_type": "credit_note", "vendor_name": "Vendor A", "amount": "-5000.00", "currency": "INR", "date": "2026-04-05", "_source_file": "d.csv", "_source_row": 5}

        # Order A: referenced credit note first
        res_a = check_duplicates([i1, i2, cn_ref, cn_unref], default_currency="INR")
        # Order B: unreferenced credit note first
        res_b = check_duplicates([i1, i2, cn_unref, cn_ref], default_currency="INR")

        # In both orders, CN-1 matches INV-100 via exact reference, leaving INV-200 active.
        # CN-999 has only 1 positive candidate (INV-200) remaining without same_ref, so it does not cancel it.
        rev_a = [x for x in res_a["lookalikes_filtered"] if x["kind"] == "credit_note_reversal"]
        rev_b = [x for x in res_b["lookalikes_filtered"] if x["kind"] == "credit_note_reversal"]
        self.assertEqual(len(rev_a), 1)
        self.assertEqual(len(rev_b), 1)
        self.assertEqual(rev_a[0]["credit_note_id"], "REC-3")
        self.assertEqual(rev_a[0]["cancelled_record_id"], "REC-1")
        self.assertEqual(rev_b[0]["credit_note_id"], "REC-3")
        self.assertEqual(rev_b[0]["cancelled_record_id"], "REC-1")
        self.assertEqual(res_a["findings"], res_b["findings"])

    def test_matching_pass2_closest_date_permutation_invariance(self) -> None:
        """Unreferenced Pass-2 matching must stably match closest-date candidate regardless of input order."""
        inv = {"invoice_id": "INV-1", "invoice_no": "INV-1", "vendor_name": "Vendor X", "amount": "10000.00", "currency": "INR", "date": "2026-04-10", "_source_file": "i.csv", "_source_row": 2}
        p_near = {"payment_id": "P-NEAR", "vendor_name": "Vendor X", "amount": "10000.00", "currency": "INR", "date": "2026-04-11", "_source_file": "p.csv", "_source_row": 2}
        p_far = {"payment_id": "P-FAR", "vendor_name": "Vendor X", "amount": "10000.00", "currency": "INR", "date": "2026-04-20", "_source_file": "p.csv", "_source_row": 3}

        # Order 1: P-FAR before P-NEAR
        res1 = check_invoice_payment_matching([inv], [p_far, p_near], default_currency="INR")
        # Order 2: P-NEAR before P-FAR
        res2 = check_invoice_payment_matching([inv], [p_near, p_far], default_currency="INR")

        # In both cases, P-NEAR (day diff 1) claims INV-1 over P-FAR (day diff 10)
        unmatched_1 = [f["payment_id"] for f in res1["findings"] if f["kind"] == "unmatched_payment"]
        unmatched_2 = [f["payment_id"] for f in res2["findings"] if f["kind"] == "unmatched_payment"]
        self.assertEqual(unmatched_1, ["P-FAR"])
        self.assertEqual(unmatched_2, ["P-FAR"])
        self.assertEqual(res1["input_summary"]["matched_exact"], 1)
        self.assertEqual(res2["input_summary"]["matched_exact"], 1)

    def test_forensics_round_trip_same_party_priority_permutation_invariance(self) -> None:
        """Round-trip detection must prioritize same-party matches regardless of payment row order."""
        inflow = {"inflow_id": "IN-1", "party_name": "Acme Corp", "amount": "100000.00", "currency": "INR", "date": "2026-05-10", "_source_file": "b.csv", "_source_row": 2}
        out_diff = {"payment_id": "OUT-DIFF", "vendor_name": "Unrelated Supplier", "amount": "100000.00", "currency": "INR", "date": "2026-05-05", "_source_file": "p.csv", "_source_row": 2}
        out_same = {"payment_id": "OUT-SAME", "vendor_name": "Acme Corp", "amount": "100000.00", "currency": "INR", "date": "2026-05-05", "_source_file": "p.csv", "_source_row": 3}

        # Order 1: OUT-DIFF before OUT-SAME
        res1 = check_forensic_red_flags(payments=[out_diff, out_same], inflows=[inflow], default_currency="INR")
        # Order 2: OUT-SAME before OUT-DIFF
        res2 = check_forensic_red_flags(payments=[out_same, out_diff], inflows=[inflow], default_currency="INR")

        rt1 = [f for f in res1["findings"] if f["kind"] == "potential_round_trip_flow"]
        rt2 = [f for f in res2["findings"] if f["kind"] == "potential_round_trip_flow"]
        self.assertEqual(len(rt1), 1)
        self.assertEqual(len(rt2), 1)
        self.assertEqual(rt1[0]["status"], "corroborated_suspicion")
        self.assertEqual(rt2[0]["status"], "corroborated_suspicion")
        self.assertEqual(rt1[0]["vendor_name"], "Acme Corp")
        self.assertEqual(rt2[0]["vendor_name"], "Acme Corp")

    def test_gst_multi_currency_followup_isolation(self) -> None:
        """GST reconciliation must strictly isolate multi-currency tax totals without blending."""
        books_multi = [
            {"gstin": "29AABCS1234E1ZP", "vendor_name": "Local Vendor", "invoice_no": "INV-INR-1", "taxable_value": "10000.00", "total_tax": "1800.00", "currency": "INR", "date": "2026-04-05", "_source_file": "b.csv", "_source_row": 2},
            {"gstin": "29AABCS1234E1ZP", "vendor_name": "Local Vendor", "invoice_no": "INV-INR-1", "taxable_value": "1.000", "total_tax": "0.001", "currency": "KWD", "date": "2026-04-05", "_source_file": "b.csv", "_source_row": 3},
        ]
        # Empty GSTR-2B so both invoices are missing_in_gstr2b
        res = check_gst_itc_reconciliation(books_multi, [{"gstin": "29AABCS9999E1ZP", "invoice_no": "DUMMY", "currency": "INR", "total_tax": "0.00", "_source_file": "g.json", "_source_row": 2}])
        inp_sum = res["input_summary"]
        expected = {"INR": "1800.00", "KWD": "0.001"}
        self.assertEqual(inp_sum["total_itc_at_risk_books_only_and_mismatch"], "INR 1800.00, KWD 0.001")
        self.assertEqual(inp_sum["itc_at_risk_by_currency"], expected)
        fup = inp_sum["vendor_followup_summary"][0]
        self.assertEqual(fup["itc_at_risk"], "INR 1800.00, KWD 0.001")
        self.assertEqual(fup["itc_at_risk_by_currency"], expected)

    def test_triage_rank_key_deterministic_tie_breaker(self) -> None:
        """Triage ranking key must provide deterministic tie-breaking on identical impact/status/kind."""
        f1 = {"id": "D-001", "kind": "exact_duplicate", "status": "corroborated_suspicion", "excess_amount": "5000.00", "currency": "INR", "vendor_name": "Alpha Ltd", "calculation": "calc 1"}
        f2 = {"id": "D-002", "kind": "exact_duplicate", "status": "corroborated_suspicion", "excess_amount": "5000.00", "currency": "INR", "vendor_name": "Beta Ltd", "calculation": "calc 2"}
        f3 = {"id": "D-003", "kind": "exact_duplicate", "status": "corroborated_suspicion", "excess_amount": "5000.00", "currency": "USD", "vendor_name": "Alpha Ltd", "calculation": "calc 3"}

        sorted_1 = sorted([f3, f2, f1], key=_rank_key)
        sorted_2 = sorted([f1, f3, f2], key=_rank_key)
        self.assertEqual([f["id"] for f in sorted_1], [f["id"] for f in sorted_2])
        # INR Alpha Ltd (f1) < INR Beta Ltd (f2) < USD Alpha Ltd (f3)
        self.assertEqual([f["id"] for f in sorted_1], ["D-001", "D-002", "D-003"])

        c_res1 = consolidate_check_results([{"check_name": "duplicates", "findings": [f3, f2, f1]}])
        c_res2 = consolidate_check_results([{"check_name": "duplicates", "findings": [f1, f2, f3]}])
        self.assertEqual(
            [(f["id"], f["title"], f["financial_impact"]) for f in c_res1["findings"]],
            [(f["id"], f["title"], f["financial_impact"]) for f in c_res2["findings"]],
        )

    def test_completeness_split_approval_exact_threshold_wording(self) -> None:
        """Split-approval detection wording must cleanly distinguish exact threshold reach from excess."""
        rows_exact = [
            {"id": "I-1", "vendor_id": "V1", "vendor_name": "SplitCo", "amount": "25000.00", "currency": "INR", "date": "2026-04-01", "_source_file": "c.csv", "_source_row": 2},
            {"id": "I-2", "vendor_id": "V1", "vendor_name": "SplitCo", "amount": "25000.00", "currency": "INR", "date": "2026-04-03", "_source_file": "c.csv", "_source_row": 3},
        ]
        res_exact = check_completeness_and_controls(invoices=rows_exact, approval_threshold=Decimal("50000"), default_currency="INR")
        f_exact = [f for f in res_exact["findings"] if f["kind"] == "possible_approval_threshold_splitting"]
        self.assertEqual(len(f_exact), 1)
        self.assertIn("reaching approval threshold of 50000.00", f_exact[0]["calculation"])
        self.assertNotIn("exceeding threshold by 0.00", f_exact[0]["calculation"])

        rows_over = [
            {"id": "I-1", "vendor_id": "V1", "vendor_name": "SplitCo", "amount": "25000.00", "currency": "INR", "date": "2026-04-01", "_source_file": "c.csv", "_source_row": 2},
            {"id": "I-2", "vendor_id": "V1", "vendor_name": "SplitCo", "amount": "25001.00", "currency": "INR", "date": "2026-04-03", "_source_file": "c.csv", "_source_row": 3},
        ]
        res_over = check_completeness_and_controls(invoices=rows_over, approval_threshold=Decimal("50000"), default_currency="INR")
        f_over = [f for f in res_over["findings"] if f["kind"] == "possible_approval_threshold_splitting"]
        self.assertEqual(len(f_over), 1)
        self.assertIn("exceeding threshold by 1.00", f_over[0]["calculation"])

    def test_sec_269st_cash_receipt_threshold(self) -> None:
        """Section 269ST prohibits cash receipts of Rs 2,00,000 or more per person per day."""
        # 1. Cash receipt of Rs 2,50,000 from Customer A -> flag
        # 2. Two cash receipts of Rs 1,10,000 each on same date from Customer B -> aggregate Rs 2,20,000 -> flag
        # 3. Cash receipt of Rs 1,50,000 from Customer C -> compliant (< Rs 2 Lakhs)
        # 4. Bank receipt of Rs 10,00,000 from Customer D -> non-cash -> compliant
        txns = [
            {"id": "R1", "customer_name": "Cust Alpha", "amount": "250000.00", "payment_mode": "cash", "date": "2026-05-10", "direction": "IN", "_source_file": "bank.csv", "_source_row": 2},
            {"id": "R2", "customer_name": "Cust Beta", "amount": "110000.00", "payment_mode": "cash", "date": "2026-05-12", "direction": "IN", "_source_file": "bank.csv", "_source_row": 3},
            {"id": "R3", "customer_name": "Cust Beta", "amount": "110000.00", "payment_mode": "cash", "date": "2026-05-12", "direction": "IN", "_source_file": "bank.csv", "_source_row": 4},
            {"id": "R4", "customer_name": "Cust Gamma", "amount": "150000.00", "payment_mode": "cash", "date": "2026-05-15", "direction": "IN", "_source_file": "bank.csv", "_source_row": 5},
            {"id": "R5", "customer_name": "Cust Delta", "amount": "1000000.00", "payment_mode": "neft", "date": "2026-05-16", "direction": "IN", "_source_file": "bank.csv", "_source_row": 6},
        ]
        res = check_finance_ops_summary(txns, default_currency="INR", jurisdiction="IN")
        findings = [f for f in res["findings"] if f["kind"] == "sec_269st_cash_receipt_limit_exceeded"]
        self.assertEqual(len(findings), 2)
        names = {f["customer_name"] for f in findings}
        self.assertEqual(names, {"Cust Alpha", "Cust Beta"})
        self.assertNotIn("Cust Gamma", names)
        self.assertNotIn("Cust Delta", names)
        alpha_f = next(f for f in findings if f["customer_name"] == "Cust Alpha")
        self.assertEqual(alpha_f["excess_amount"], "250000.00")
        self.assertIn("Section 269ST threshold of INR 200000.00", alpha_f["calculation"])
        beta_f = next(f for f in findings if f["customer_name"] == "Cust Beta")
        self.assertEqual(beta_f["excess_amount"], "220000.00")
        self.assertIn("2 cash receipt(s)", beta_f["calculation"])

    def test_banker_drawing_power_ineligible_ar_annotation(self) -> None:
        """Receivables older than 90 days must be summarized as ineligible for bank drawing power."""
        open_items = [
            {"id": "AR-1", "customer_name": "Cust A", "amount": "50000.00", "currency": "INR", "date": "2026-01-01", "ledger_side": "AR"},
            {"id": "AR-2", "customer_name": "Cust B", "amount": "30000.00", "currency": "INR", "date": "2026-04-15", "ledger_side": "AR"},
            {"id": "AP-1", "vendor_name": "Supp C", "amount": "40000.00", "currency": "INR", "date": "2026-01-01", "ledger_side": "AP"},
        ]
        res = check_finance_ops_summary(
            transactions=[],
            open_invoices=open_items,
            as_of_date="2026-05-01",
            ageing_basis="invoice_date",
            default_currency="INR",
        )
        ineligible_map = res["input_summary"].get("banker_drawing_power_ineligible_ar", {})
        self.assertIn("INR", ineligible_map)
        # AR-1 is dated 2026-01-01 (120 days old > 90 days), AR-2 is dated 2026-04-15 (16 days old)
        self.assertEqual(ineligible_map["INR"], "50000.00")

    def test_quarter_end_credit_note_washing_extended_horizon(self) -> None:
        """Credit note washing on day 20 of following quarter must be detected under extended opening month window."""
        invoices = [
            {
                "invoice_id": "INV-MAR-STUFF",
                "invoice_no": "INV-MAR-STUFF",
                "vendor_id": "V-WASH",
                "vendor_name": "Washing Vendor",
                "date": "2026-03-30",
                "amount": "100000.00",
                "currency": "INR",
                "_source_file": "invoices.csv",
                "_source_row": 2,
            },
            {
                "invoice_id": "CN-APR-WASH",
                "invoice_no": "CN-APR-WASH",
                "invoice_ref": "INV-MAR-STUFF",
                "vendor_id": "V-WASH",
                "vendor_name": "Washing Vendor",
                "date": "2026-04-20",
                "amount": "-80000.00",
                "record_type": "credit_note",
                "currency": "INR",
                "_source_file": "invoices.csv",
                "_source_row": 3,
            },
        ]
        payments = [
            {
                "payment_id": "PAY-DUMMY",
                "vendor_id": "V-OTHER",
                "vendor_name": "Other Vendor",
                "date": "2026-04-15",
                "amount": "5000.00",
                "currency": "INR",
                "_source_file": "payments.csv",
                "_source_row": 2,
            }
        ]
        res = check_invoice_payment_matching(
            invoices=invoices,
            payments=payments,
            as_of_date="2026-04-30",
            default_currency="INR",
        )
        wash = [f for f in res["findings"] if f["kind"] == "period_end_credit_note_washing"]
        self.assertEqual(len(wash), 1)
        self.assertEqual(wash[0]["invoice_id"], "INV-MAR-STUFF")
        self.assertEqual(wash[0]["excess_amount"], "80000.00")

    def test_split_threshold_sister_concerns_pan_linking(self) -> None:
        """Invoices across sister concerns under different vendor IDs sharing a PAN must be grouped for threshold splitting."""
        rows = [
            {
                "id": "INV-SISTER-1",
                "vendor_id": "V-ALPHA",
                "vendor_name": "Alpha Corp LLP",
                "gstin": "27AAACL1234F1Z5",
                "amount": "28000.00",
                "currency": "INR",
                "date": "2026-04-02",
                "_source_file": "invoices.csv",
                "_source_row": 2,
            },
            {
                "id": "INV-SISTER-2",
                "vendor_id": "V-BETA",
                "vendor_name": "Alpha Logistics",
                "gstin": "29AAACL1234F2Z4",
                "amount": "26000.00",
                "currency": "INR",
                "date": "2026-04-05",
                "_source_file": "invoices.csv",
                "_source_row": 3,
            },
        ]
        res = check_completeness_and_controls(
            invoices=rows,
            approval_threshold=Decimal("50000.00"),
            default_currency="INR",
            jurisdiction="IN",
        )
        split_findings = [f for f in res["findings"] if f["kind"] == "possible_approval_threshold_splitting"]
        self.assertEqual(len(split_findings), 1)
        f = split_findings[0]
        self.assertIn("PAN:AAACL1234F", f["vendor_key"])
        self.assertIn("Alpha Corp LLP / Alpha Logistics", f["vendor_name"])
        self.assertEqual(f["combined_amount"], "54000.00")
        self.assertIn("linked across sister concerns via PAN AAACL1234F", f["calculation"])

    def test_cross_border_import_of_services_rcm_advisory(self) -> None:
        """Overseas disbursements in non-INR currency without Indian GSTIN must emit an Import of Services RCM advisory."""
        books = [
            {
                "invoice_no": "INV-LOCAL-1",
                "supplier_gstin": "29AABCS1234E1ZP",
                "vendor_name": "Local Vendor",
                "date": "2026-04-10",
                "taxable_value": "10000.00",
                "igst": "1800.00",
                "cgst": "0.00",
                "sgst": "0.00",
                "total_tax": "1800.00",
                "currency": "INR",
                "_source_file": "pr.csv",
                "_source_row": 2,
            }
        ]
        gstr2b = [
            {
                "invoice_no": "INV-LOCAL-1",
                "gstin": "29AABCS1234E1ZP",
                "vendor_name": "Local Vendor",
                "invoice_date": "2026-04-10",
                "taxable_value": "10000.00",
                "igst": "1800.00",
                "cgst": "0.00",
                "sgst": "0.00",
                "total_tax": "1800.00",
                "itcavl": "Y",
                "currency": "INR",
                "_source_file": "g2b.json",
                "_source_row": 2,
            }
        ]
        payments = [
            {
                "payment_id": "PAY-DOMESTIC",
                "supplier_gstin": "29AABCS1234E1ZP",
                "vendor_name": "Local Vendor",
                "invoice_ref": "INV-LOCAL-1",
                "date": "2026-05-01",
                "amount": "11800.00",
                "currency": "INR",
                "_source_file": "pays.csv",
                "_source_row": 2,
            },
            {
                "payment_id": "PAY-OVERSEAS-1",
                "vendor_name": "Cloud Hosting Corp",
                "invoice_ref": "AWS-2026-04",
                "date": "2026-05-02",
                "amount": "1500.00",
                "currency": "USD",
                "_source_file": "pays.csv",
                "_source_row": 3,
            },
            {
                "payment_id": "PAY-OVERSEAS-2",
                "vendor_name": "Dev Tools Inc",
                "invoice_ref": "GH-2026-04",
                "date": "2026-05-03",
                "amount": "500.00",
                "currency": "USD",
                "_source_file": "pays.csv",
                "_source_row": 4,
            },
        ]
        res = check_gst_itc_reconciliation(
            books=books,
            gstr2b=gstr2b,
            payments=payments,
            as_of_date="2026-05-15",
            default_currency="INR",
        )
        rcm_cov = [c for c in res["coverage_limitations"] if c["kind"] == "cross_border_import_of_services_rcm_advisory"]
        self.assertEqual(len(rcm_cov), 1)
        self.assertEqual(rcm_cov[0]["payment_count"], 2)
        self.assertEqual(rcm_cov[0]["amounts_by_currency"]["USD"], "2000.00")
        self.assertIn("IGST Act, 2017", rcm_cov[0]["detail"])
        self.assertIn("Reverse Charge Mechanism (RCM)", rcm_cov[0]["detail"])

    def test_contact_normalization_properties(self) -> None:
        """Centralized phone, email, and address normalizers must canonicalize cleanly without data distortion."""
        self.assertEqual(normalize_phone("+91 98765-43210"), "9876543210")
        self.assertEqual(normalize_phone("022 1234567"), "0221234567")
        self.assertEqual(normalize_phone("12345"), "")  # under 7 digits rejected
        self.assertEqual(normalize_email("  User.Test@Domain.CO.IN  "), "user.test@domain.co.in")
        self.assertEqual(normalize_email("invalid-email"), "")  # missing @ rejected
        self.assertEqual(
            normalize_address("  123,  MG Road,   Near Metro Station, Bangalore  "),
            "123, mg road, near metro station, bangalore",
        )
        self.assertEqual(normalize_address("short"), "")  # under 10 chars rejected

    def test_forensics_configurable_round_trip_and_benford_window(self) -> None:
        """Configurable round-trip window and Benford sample size thresholds must override hardcoded defaults."""
        outflow = {
            "payment_id": "OUT-1",
            "vendor_name": "Nexus Trading",
            "amount": "100000.00",
            "currency": "INR",
            "date": "2026-04-01",
            "_source_file": "p.csv",
            "_source_row": 2,
        }
        inflow = {
            "inflow_id": "IN-1",
            "party": "Nexus Trading",
            "amount": "100000.00",
            "currency": "INR",
            "date": "2026-04-20",  # 19 days later
            "_source_file": "inf.csv",
            "_source_row": 2,
        }
        # 1. Default 14-day window should NOT match 19-day round-trip
        res_default = check_forensic_red_flags(
            payments=[outflow],
            inflows=[inflow],
            default_currency="INR",
        )
        self.assertFalse(any(f["kind"] == "potential_round_trip_flow" for f in res_default["findings"]))

        # 2. Configured 25-day window MUST match 19-day round-trip
        res_expanded = check_forensic_red_flags(
            payments=[outflow],
            inflows=[inflow],
            round_trip_window_days=25,
            default_currency="INR",
        )
        rt_findings = [f for f in res_expanded["findings"] if f["kind"] == "potential_round_trip_flow"]
        self.assertEqual(len(rt_findings), 1)
        self.assertEqual(rt_findings[0]["excess_amount"], "100000.00")

    def test_triage_discrepancies_family_inference(self) -> None:
        """Standalone discrepancy findings without check_name must infer 'discrepancies' family."""
        self.assertEqual(_infer_check_family("", "rate_overbilling"), "discrepancies")
        self.assertEqual(_infer_check_family("", "quantity_overbilling_vs_delivery"), "discrepancies")
        self.assertEqual(_infer_check_family("", "line_arithmetic_discrepancy"), "discrepancies")
        self.assertEqual(_infer_check_family("", "invoice_footing_discrepancy"), "discrepancies")

    def test_finmath_unified_helpers_properties(self) -> None:
        """Verify mathematical invariance of decimal_median, parse_optional_date, and normalize_actor."""
        from finmath import decimal_median, normalize_actor, parse_optional_date

        # 1. decimal_median invariance
        self.assertEqual(decimal_median([]), Decimal("0"))
        self.assertEqual(decimal_median([Decimal("42")]), Decimal("42"))
        self.assertEqual(decimal_median([Decimal("10"), Decimal("20"), Decimal("30")]), Decimal("20"))
        self.assertEqual(decimal_median([Decimal("10"), Decimal("20"), Decimal("30"), Decimal("40")]), Decimal("25"))
        # Unordered input must produce same median
        self.assertEqual(decimal_median([Decimal("40"), Decimal("10"), Decimal("30"), Decimal("20")]), Decimal("25"))

        # 2. parse_optional_date multi-format fallback
        self.assertIsNone(parse_optional_date(None))
        self.assertIsNone(parse_optional_date(""))
        self.assertEqual(str(parse_optional_date("2024-03-15")), "2024-03-15")
        self.assertEqual(str(parse_optional_date("15-03-2024")), "2024-03-15")
        self.assertEqual(str(parse_optional_date("15/03/2024")), "2024-03-15")
        self.assertEqual(str(parse_optional_date("2024-03-15T14:30:00Z")), "2024-03-15")

        # 3. normalize_actor identity equivalence
        self.assertEqual(normalize_actor(""), "")
        self.assertEqual(normalize_actor("Rajesh.Sharma"), "rajesh sharma")
        self.assertEqual(normalize_actor("rajesh.sharma@company.com"), "rajesh sharma@company.com")
        self.assertEqual(normalize_actor("  JOHN_DOE  "), "john doe")

    def test_coercion_guards_boolean_and_round_sum_decimal(self) -> None:
        """Verify strict coercion guards: 'false' string does not coerce to True in amendment checks, and round sums use pure Decimal."""
        from checks.gst_reconcile import _normalize_gst_row
        from checks.forensics import check_forensic_red_flags

        # 1. 'is_amendment' with 'false' string must evaluate to False (preventing false supersession)
        norm_false = _normalize_gst_row(
            {"invoice_no": "INV-01", "gstin": "27AAPFU0939F1ZV", "is_amendment": "false", "taxable_value": "1000", "currency": "INR"},
            default_currency="INR",
        )
        self.assertFalse(norm_false["is_amendment"])

        norm_true = _normalize_gst_row(
            {"invoice_no": "INV-02", "gstin": "27AAPFU0939F1ZV", "is_amendment": "true", "taxable_value": "1000", "currency": "INR"},
            default_currency="INR",
        )
        self.assertTrue(norm_true["is_amendment"])

        # 2. Round-sum pure Decimal: values like 50000.00 must qualify without int coercion errors
        pays = [
            {"payment_id": "P1", "vendor_name": "Consult Co", "date": "2024-03-10", "amount": "50000.00", "currency": "INR"},
            {"payment_id": "P2", "vendor_name": "Consult Co", "date": "2024-03-25", "amount": "50000.00", "currency": "INR"},
        ]
        res = check_forensic_red_flags(payments=pays, default_currency="INR")
        round_finds = [f for f in res["findings"] if f["kind"] == "round_sum_high_value_anomalies"]
        self.assertEqual(len(round_finds), 1)


if __name__ == "__main__":
    unittest.main()
