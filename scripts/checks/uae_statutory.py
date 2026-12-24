"""UAE-specific statutory & tax screening checks (AED / FTA TRN & VAT / Corporate Tax / WPS).

Isolated module: never executed for non-UAE entities unless UAE jurisdiction is
configured or proven in entity records. Statutory rules carry
`review_status="unvalidated_pending_practitioner_review"`.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from checks.statutory_common import (
    CLAIMED_FIELDS,
    INPUT,
    ISO_DATE,
    OUTPUT,
    REVIEW_STATUS,
    SIDE_FIELDS,
    vat_allowance,
    WHOLE_FILE,
    EntityIndex,
    FindingsBuilder,
    Limitations,
    QuestionedVat,
    RecordReader,
    RegistrationEvidence,
    Row,
    Scope,
    add_months,
    is_blank_label,
    load_rules,
    lost_digits,
    month_end,
    negative_provision,
    pair_scopes,
    parse_month,
    period_last_day,
    registration_evidence,
    registration_question,
    row_reference,
    rule_on,
    same_id,
    settle_versions,
    token,
    trade_side,
    without_decimal,
    yes_no,
)
from checks.statutory_repeats import Columns, RepeatedFiles, SameRows
from finmath import (
    FinDataError,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
)

_RULES_PATH = Path(__file__).resolve().parents[2] / "references" / "uae-statutory-rules.json"
_UAE_TRN_RE = re.compile(r"^100\d{12}$")
_ZERO_AMOUNT = Decimal("0")
_HUNDRED = Decimal("100")
_STANDARD = {"standard", "standard_rate", "standard_rated", "standard_rated_5", "standard_5", "taxable"}
_ZERO = {"zero", "zero_rate", "export"}
_NOT_CHARGED = {"exempt", "out_of_scope"}
_OTHER_RATES = {"mixed_rate", "designated_zone", "reverse_charge"}
_VEHICLES = {
    "motor_vehicle", "vehicle", "car", "motor_car", "company_car", "company_vehicle", "passenger_car", "passenger_vehicle",
    "automobile", "fleet", "fleet_vehicle", "vehicle_lease", "vehicle_leasing", "vehicle_purchase", "vehicle_rental",
    "vehicle_hire", "car_lease", "car_leasing", "car_purchase", "car_rental", "car_hire", "motor_vehicle_expense", "vehicle_expense",
}
_ENTERTAINMENT = {
    "entertainment", "client_entertainment", "customer_entertainment", "business_entertainment", "entertainment_expense",
    "hospitality", "client_hospitality", "customer_hospitality", "entertainment_and_hospitality", "hospitality_and_entertainment",
}
_CAPITAL_ASSETS = {"capital_asset", "fixed_asset", "asset_sale", "asset_disposal", "capital_asset_sale", "capital_asset_disposal",
                   "sale_of_capital_asset", "disposal_of_capital_asset", "fixed_asset_sale", "fixed_asset_disposal",
                   "sale_of_fixed_asset", "disposal_of_fixed_asset"}
_MAINLAND = {"mainland", "main_land", "mainland_llc", "mainland_company", "onshore"}
_REGISTRATION_FIELDS = ("filing_registration_id", "vat_registration_id", "registration_id", "own_trn", "entity_trn")
_OWN_TRN_FIELDS = ("own_trn", "entity_trn", "vat_registration_id", "filing_registration_id", "registration_id")
_PLAIN_TRN_FIELDS = ("trn", "uae_trn", "tax_registration_number")


def load_uae_rules() -> dict[str, Any]:
    return load_rules(_RULES_PATH)


def is_valid_uae_trn(value: str) -> bool:
    """Validate UAE Federal Tax Authority 15-digit TRN format (starts with 100)."""
    return bool(_UAE_TRN_RE.match(re.sub(r"[\s.-]+", "", without_decimal(value))))


def _is_zero_rated(treatment: str) -> bool:
    return treatment in _ZERO or treatment.startswith("zero_rated")


def _supplier_trn(row: Row) -> str:
    value = first_supplied(row, "trn", "uae_trn", "tax_registration_number")
    return "" if is_blank_label(value) else without_decimal(value)


def _category(value: Any) -> str:
    """Treat 'Motor Vehicles' and 'motor vehicle' as the same category."""
    words = token(value).split("_")
    return "_".join(word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word for word in words)


def _treatment(value: Any) -> str:
    """Give one word to labels that mean the same VAT treatment."""
    words = token(value)
    return "standard" if words in _STANDARD else "zero" if _is_zero_rated(words) else words


_TEXTS: dict[str, Callable[[Any], Hashable]] = {
    **dict.fromkeys(("vat_treatment", "supply_type"), _treatment), **dict.fromkeys(SIDE_FIELDS, lambda value: trade_side(value) or token(value)),
    **dict.fromkeys(("category", "expense_category"), _category)}
_COLUMNS = {
    "vat_books": Columns((("net_amount", "taxable_value"), ("vat_amount", "tax_amount"), CLAIMED_FIELDS), ("period", "vat_period"), key=("invoice_id", "record_id", "doc_no"),
                         registration=_REGISTRATION_FIELDS, texts=_TEXTS),
    "vat_return": Columns((("output_vat",), ("input_vat",)), ("period", "vat_period"), others=("period_end", "tax_period_end", "filed_date", "submission_date"), registration=_REGISTRATION_FIELDS),
    "tax_summary": Columns((("taxable_income", "net_profit"), ("ct_provision", "tax_provision"), ("revenue", "total_revenue"))),
    "payroll_register": Columns((("net_pay", "net_salary", "amount"),), ("period", "pay_period"), ("employee_id", "labour_card_no"), others=("pay_date", "payment_date")),
    "wps_transfers": Columns((("paid_amount", "wps_amount", "amount"),), ("period", "pay_period"), ("employee_id", "labour_card_no"), others=("transfer_date", "payment_date")),
    "revenue": Columns((("taxable_supplies", "net_amount", "amount"), ("taxable_expenses",)), ("period", "month", "date", "invoice_date"), key=("invoice_id", "record_id", "doc_no"),
                       registration=_REGISTRATION_FIELDS, texts=_TEXTS),
}


@dataclass
class _Audit:
    rules: dict[str, Any]
    currency: str
    tolerance: Decimal
    reader: RecordReader
    findings: FindingsBuilder
    limits: Limitations
    entities: EntityIndex
    questioned: QuestionedVat
    same: SameRows
    repeats: RepeatedFiles
    obligations: list[dict[str, Any]] = field(default_factory=list)

    def aed(self, value: Decimal) -> str:
        return fmt_report_amount(value, self.currency)

    def company(self, row: Row) -> str:
        return self.entities.label(self.entities.key(row))

    # VAT book lines

    def vat_day(self, row: Row) -> date | None:
        """Tax follows the date of supply. Use the invoice date, then the period, when it is not recorded."""
        return (self.reader.day(row, "supply_date") or self.reader.day(row, "invoice_date", "issue_date")
                or period_last_day(self.reader.period(row, "period", "vat_period")))

    def dated_rule(self, rows: list[dict[str, Any]], day: date | None, row: Row, topic: str) -> dict[str, Any] | None:
        if day is None:
            if len(rows) != 1:
                self.limits.row("uae_rule_date_unknown", f"record(s) have no usable date, so the {topic} rule could not be chosen", row)
                return None
            self.limits.row("uae_rule_date_unknown", f"record(s) have no usable date, so the {topic} rule in force since {rows[0]['effective_from']} was assumed", row)
            return rows[0]
        rule = rule_on(rows, day)
        if rule is None:
            self.limits.row("uae_rule_date_outside_range", f"record(s) are dated outside the {topic} rules in this pack, so that check was not run", row, day)
        return rule

    def vat(self, row: Row) -> Decimal | None:
        return self.reader.signed(row, self.reader.money(row, "vat_amount", "tax_amount"))

    def check_vat_books(self, books: list[Row]) -> None:
        for row in self.same.copies(books):
            self.limits.row("uae_vat_repeated_rows", "VAT book line(s) repeat another line. Each was tested once | Check whether the file was loaded twice.", row)
        books = self.same.current(books)
        lines_by_bad_trn: dict[str, list[Row]] = defaultdict(list)
        for row in books:
            trn = _supplier_trn(row)
            if lost_digits(trn):
                self.limits.row("uae_trn_damaged", "line(s) have a TRN that a spreadsheet shortened, so its last digits are lost and it was not checked | Export the TRN column as text and run this again.", row, trn)
            elif trn and not is_valid_uae_trn(trn):
                lines_by_bad_trn[re.sub(r"[\s.-]+", "", trn)].append(row)
        for rows in lines_by_bad_trn.values():
            trn = _supplier_trn(rows[0])
            invoice = str(first_supplied(rows[0], "invoice_id", "record_id", "doc_no") or "?")
            others = f" and {len(rows) - 1} other line(s)" if len(rows) > 1 else ""
            self.findings.add("uae_invalid_trn", "medium", f"UAE TRN '{trn}' on '{invoice}'{others} does not match 15-digit FTA format (100xxxxxxxxxxxx).",
                              [(row, f"trn={trn}") for row in rows],
                              ["Non-VAT-registered or overseas supplier, or a redacted placeholder TRN."], trn=trn, invoice_id=invoice)
        for row in books:
            self.check_vat_line(row)

    def check_vat_line(self, row: Row) -> None:
        invoice = str(first_supplied(row, "invoice_id", "record_id", "doc_no") or "?")
        net, vat = self.reader.signed(row, self.reader.money(row, "net_amount", "taxable_value")), self.vat(row)
        treatment = token(first_supplied(row, "vat_treatment", "supply_type"))
        side_label = first_supplied(row, *SIDE_FIELDS)
        side = trade_side(side_label)
        if side is None:
            self.limits.row("uae_vat_side_unknown", "VAT line(s) do not say clearly whether they are a sale or a purchase, so the supplier TRN, blocked VAT,"
                            " invoice timing and return checks left them out | Label each line 'sale' or 'purchase'.", row, side_label)
        # Each entry is one way to question the same VAT. Only the largest carries the amount.
        shared: list[tuple[dict[str, Any], Decimal, Decimal, bool]] = []
        self.check_vat_rate(row, invoice, net, vat, treatment, shared)
        claimed = self.reader.claimed(row, "vat_amount", "tax_amount") if side == INPUT else None
        if claimed is not None and claimed > 0:
            self.check_input_vat(row, invoice, claimed, treatment, shared)
        self.questioned.settle(row, shared)
        if side == OUTPUT:
            self.check_invoice_timing(row, invoice, net, vat, treatment)

    def check_vat_rate(self, row: Row, invoice: str, net: Decimal | None, vat: Decimal | None, treatment: str,
                       shared: list[tuple[dict[str, Any], Decimal, Decimal, bool]]) -> None:
        if net is None or vat is None or net == 0:
            self.limits.row("uae_vat_rate_not_checked", "line(s) lack a usable net or VAT amount", row)
            return
        if treatment in _OTHER_RATES:
            return
        zero_rated, standard = _is_zero_rated(treatment), treatment in _STANDARD
        known = standard or zero_rated or treatment in _NOT_CHARGED
        if treatment and not known:
            self.limits.row("uae_vat_treatment_not_recognised", "line(s) use a VAT treatment label this check does not know, so either 0% or the standard rate was accepted", row, treatment)
        if not known and vat == 0:
            self.limits.row("uae_vat_treatment_unknown", "line(s) carry no VAT and no usable treatment | Confirm zero-rated, exempt or out of scope.", row)
        rule = self.dated_rule(self.rules["vat"]["standard_rate"], self.vat_day(row), row, "VAT rate")
        if rule is None:
            return
        rate = Decimal(rule["rate_pct"])
        expected = (rate,) if standard else (_ZERO_AMOUNT,) if known else (_ZERO_AMOUNT, rate)
        actual = vat / net * _HUNDRED
        # Compared in money, because a small percentage of a large invoice is a large amount.
        if any(abs(quantize_money(net * option / _HUNDRED, self.currency) - vat) <= vat_allowance(net, vat, option) for option in expected):
            return
        shown = quantize_money(actual, self.currency)
        stated = f" recorded as '{treatment}'" if treatment else ""
        wanted = " or ".join(str(option) for option in expected)
        if len(expected) == 1:
            correction = quantize_money(net * expected[0] / _HUNDRED, self.currency) - vat
            gap = f" VAT is {self.aed(vat)} on {self.aed(net)}, a difference of {self.aed(abs(correction))}. Check the treatment, then correct the invoice or the entry."
        else:
            gap = " No amount is given, because the VAT treatment is not known. Confirm the treatment first."
        finding = self.findings.add(
            "uae_vat_rate_anomaly", "medium", f"Invoice '{invoice}'{stated} has an effective VAT rate of {shown}%, expected {wanted}%.{gap}",
            [(row, f"net={net}, vat={vat}")], ["Mixed supply, a rounding or currency difference, or another fee included in the tax column."],
            invoice_id=invoice, rate_pct=str(shown))
        if len(expected) == 1:
            shared.append((finding, abs(correction), correction, False))

    def check_input_vat(self, row: Row, invoice: str, vat: Decimal, treatment: str,
                        shared: list[tuple[dict[str, Any], Decimal, Decimal, bool]]) -> None:
        word = "reclaimed" if first_supplied(row, *CLAIMED_FIELDS) is not None else "recorded"
        if not _supplier_trn(row) and treatment not in _NOT_CHARGED | {"reverse_charge"}:
            finding = self.findings.add(
                "uae_input_vat_without_supplier_trn", "medium",
                f"Input VAT {self.aed(vat)} is {word} on '{invoice}' without a supplier TRN. A tax invoice must show it.",
                [(row, f"vat={vat}")], ["The TRN may be on the original invoice but missing from this export."], invoice_id=invoice)
            shared.append((finding, vat, -vat, True))
        label = first_supplied(row, "expense_category", "category")
        category, vehicle_use = _category(label), token(row.get("vehicle_use"))
        personal = yes_no(row.get("personal_use_available"))
        if category in _ENTERTAINMENT:
            finding = self.findings.add(
                "uae_blocked_input_vat", "medium",
                f"Input VAT {self.aed(vat)} is {word} on '{invoice}' under '{str(label).strip()}'. Entertainment of non-employees, including hospitality, is generally not recoverable.",
                [(row, f"category={category}, vat={vat}")],
                ["Food and drink in the normal course of a meeting, or the VAT was already excluded from the return."], invoice_id=invoice)
            shared.append((finding, vat, -vat, True))
            return
        if category not in _VEHICLES and personal is not True and not vehicle_use:
            if category:
                self.limits.row("uae_expense_category_not_tested", "purchase line(s) have a category this check does not link to entertainment or vehicles,"
                                " so blocked VAT was not tested on them | Check whether any of them covers hospitality or a vehicle.", row, label)
            else:
                self.limits.row("uae_expense_category_unknown", "purchase line(s) have no expense category, so blocked VAT on entertainment and vehicles was not tested", row)
            return
        rule = self.dated_rule(self.rules["vat"]["blocked_input_tax"], self.vat_day(row), row, "blocked input VAT")
        if rule is None or vehicle_use in rule["vehicle_exceptions"] or personal is False:
            return
        if personal is None:
            self.limits.row("uae_vehicle_input_vat_unknown", "vehicle purchase line(s) do not say how the vehicle is used"
                            " | Say whether each vehicle is rented to customers or available for personal use.", row)
            return
        subject = "relates to a vehicle available for personal use, so recovery is generally blocked" if category in _VEHICLES or vehicle_use else (
            "is marked as available for personal use. If it is a motor vehicle, recovery is generally blocked")
        finding = self.findings.add(
            "uae_blocked_input_vat", "medium", f"Input VAT {self.aed(vat)} {word} on '{invoice}' {subject}.", [(row, f"category={category}, vat={vat}")],
            ["The vehicle carries more than 10 people, or is rented to customers, a licensed taxi or an emergency vehicle."], invoice_id=invoice)
        shared.append((finding, vat, -vat, True))

    def check_invoice_timing(self, row: Row, invoice: str, net: Decimal | None, vat: Decimal | None, treatment: str) -> None:
        if treatment in _NOT_CHARGED | {"reverse_charge"} or _is_zero_rated(treatment):
            return
        issued = self.reader.day(row, "invoice_date", "issue_date")
        if self.reader.is_credit(row) or (net if net is not None else vat or _ZERO_AMOUNT) < 0:
            event = self.reader.day(row, "credit_event_date", "adjustment_date")
            if issued is None or event is None:
                self.limits.row("uae_credit_note_timing_not_checked", "credit note line(s) lack an issue date or the date of the return, price change or other event behind them"
                                " | Add credit_event_date to test the credit note time limit.", row)
                return
            rule = self.dated_rule(self.rules["vat"]["credit_note_issue_days"], event, row, "credit note timing")
            if rule and issued > event + timedelta(days=rule["days"]):
                self.findings.add("uae_credit_note_issued_late", "low",
                                  f"Credit note '{invoice}' was issued {(issued - event).days} days after the event that caused it. The limit is {rule['days']} days.",
                                  [(row, f"credit_event_date={event}, issued={issued}")], ["The recorded event date may be the date it was noticed."], invoice_id=invoice)
            return
        supplied = self.reader.day(row, "supply_date")
        if issued is None or supplied is None:
            self.limits.row("uae_invoice_timing_not_checked", "sales line(s) lack a usable supply date or invoice date, so late invoicing was not tested", row)
            return
        rule = self.dated_rule(self.rules["vat"]["tax_invoice_issue_days"], supplied, row, "tax invoice timing")
        if rule and issued > supplied + timedelta(days=rule["days"]):
            self.findings.add("uae_tax_invoice_issued_late", "low",
                              f"Invoice '{invoice}' was issued {(issued - supplied).days} days after supply. The general limit is {rule['days']} days.",
                              [(row, f"supply_date={supplied}, invoice_date={issued}")],
                              ["A monthly summary invoice, or a date of supply set by payment or contract terms."], invoice_id=invoice)

    # VAT returns

    def compare_vat_return(self, scope: Scope) -> None:
        name = f"{scope.period} return" + (f" of '{scope.label}'" if scope.label else "")
        if not scope.right:
            self.limits.add(f"uae_vat_return_missing: no return was supplied to match the {scope.period} VAT book lines{f' of {scope.label!r}' if scope.label else ''}, so they were not compared.")
            return
        if not scope.left:
            self.limits.add(f"uae_vat_books_missing: no VAT book lines match the {name}, so it was not compared. Check that both files use the same company, registration and period labels.")
            return
        if len(scope.right) > 1:
            stated = {tuple(self.reader.money(row, key) for key in ("output_vat", "input_vat")) for row in scope.right}
            if len(stated) > 1:
                self.limits.add(f"uae_vat_return_repeated: there are {len(scope.right)} different versions of the {name}, so none was compared. Keep only the final one.")
                return
            self.limits.add(f"uae_vat_return_repeated: the {name} appears {len(scope.right)} times with the same figures. It was compared once.")
        self.repeats.check_scope(scope)
        returned = scope.right[0]
        company: dict[str, Any] = {"entity": scope.label} if scope.label else {}
        sides = [(row, trade_side(first_supplied(row, *SIDE_FIELDS))) for row in scope.left]
        amounts = [(row, side, self.reader.claimed(row, "vat_amount", "tax_amount") if side == INPUT else self.vat(row)) for row, side in sides]
        unplaced = [(row, vat) for row, side, vat in amounts if side is None]
        unplaced_total = sum((abs(vat) for _, vat in unplaced if vat is not None), _ZERO_AMOUNT)
        repeated_unplaced = {id(row) for row in self.same.copies(row for row, _ in unplaced)}
        for key, wanted in (("output_vat", OUTPUT), ("input_vat", INPUT)):
            figure = self.reader.money(returned, key)
            if figure is None:
                self.limits.add(f"uae_vat_return_{key}_unknown: the {name} does not show a usable {key}.")
                continue
            lines = [(row, vat) for row, side, vat in amounts if side == wanted]
            if any(vat is None for _, vat in (*lines, *unplaced)):
                self.limits.add(f"uae_vat_books_incomplete: some {scope.period} {key} lines have no VAT amount, so the {name} was not compared for {key}.")
                continue
            booked = sum((vat for _, vat in lines if vat is not None), _ZERO_AMOUNT)
            gap = figure - booked
            if abs(gap) <= self.tolerance:
                continue
            settled = self.repeats.weigh(gap, [("VAT book", [(row, -vat) for row, vat in lines if vat is not None])], self.tolerance)
            self.repeats.ask("uae_vat_return_mismatch", settled, name)
            if settled.closed:
                continue
            gap, ids, unclear, unclear_total = settled.gap, settled.ids, unplaced, unplaced_total
            if ids:
                lines, unclear = [line for line in lines if id(line[0]) not in ids], [line for line in unplaced if id(line[0]) not in repeated_unplaced]
                booked, unclear_total = figure - gap, sum((abs(vat) for _, vat in unclear if vat is not None), _ZERO_AMOUNT)
            statement = f"{name} shows {key} {self.aed(figure)} and the books show {self.aed(booked)}"
            left_out = self.questioned.left_out((row for row, _ in lines), -gap, self.tolerance, f"The {key} on the {name}") if wanted == INPUT else None
            if left_out is not None:
                self.limits.add(f"uae_vat_return_leaves_out_questioned_vat: the {statement}. The difference of {self.aed(-gap)} is the VAT questioned in the invoice findings, so the return appears to leave it out."
                                " Confirm that this was intended.")
                continue
            if abs(gap) <= unclear_total + self.tolerance:
                self.limits.add(f"uae_vat_return_not_concluded: the {statement}, but {len(unclear)} book line(s) with {self.aed(unclear_total)} of VAT have no clear"
                                " sale or purchase label and could explain the difference.")
                continue
            remaining, note = abs(gap) - unclear_total, settled.note
            if unclear_total:
                note += f" Lines with no clear sale or purchase label could explain up to {self.aed(unclear_total)}, so only the rest is counted."
            corrections = [change for row, _ in lines if (change := self.questioned.carried.get(id(row))) is not None and (change > 0) == (gap > 0)]
            already = min(remaining, abs(sum(corrections, _ZERO_AMOUNT)))
            if already:
                remaining -= already
                note += f" {self.aed(already)} of this may be the same VAT already counted in the invoice findings, so it is not counted again."
            self.findings.add(
                "uae_vat_return_mismatch", "high", f"UAE VAT 201 {scope.period} {key}: return {self.aed(figure)} vs books {self.aed(booked)}.{note} Trace the difference line by line before correcting the return.",
                [(returned, f"{key}={figure}"), *((row, f"{key}={vat}") for row, vat in lines), *((row, f"no side label, vat={vat}") for row, vat in unclear)],
                ["Blocked entertainment/motor vehicle input VAT or reverse-charge adjustment."],
                amount=remaining if remaining > self.tolerance else None, period=scope.period, **company)

    def check_return_dates(self, returns: list[Row]) -> None:
        for row in self.same.current(returns):
            end = self.reader.day(row, "period_end", "tax_period_end")
            if end is None:
                self.limits.row("uae_vat_due_date_not_calculated", "VAT return row(s) have no usable period end, so no due date is given", row)
                continue
            rule = self.dated_rule(self.rules["vat"]["return_due_days_after_period_end"], end, row, "VAT return due date")
            if rule is None:
                continue
            due, company = end + timedelta(days=rule["days"]), self.company(row)
            registration = first_supplied(row, *_REGISTRATION_FIELDS)
            self.obligations.append({"obligation": "VAT return and payment", "entity": company or None, "registration": registration, "period_end": str(end),
                                     "due_date": str(due), "basis": rule["citation"], "citations": [make_citation(row, f"period_end={end}")]})
            filed = self.reader.day(row, "filed_date", "submission_date")
            if filed is None:
                self.limits.row("uae_vat_filing_date_unknown", "VAT return row(s) have no usable filing date, so late filing was not tested", row)
            elif filed > due:
                whose = f" of '{company}'" if company else ""
                fields: dict[str, Any] = {"entity": company} if company else {}
                self.findings.add("uae_vat_return_filed_late", "medium", f"The VAT return{whose} for the period ended {end} was filed on {filed}, after {due}.",
                                  [(row, f"filed_date={filed}")], ["The FTA directed another date, or the due date fell on a non-working day."],
                                  period=str(end), **fields)

    # Corporate Tax

    def tax_period(self, row: Row, entity: str) -> tuple[date | None, date | None, bool]:
        """Return start, end and whether Corporate Tax can apply. The law looks at the date the period starts."""
        start, end = self.reader.day(row, "period_start", "tax_period_start"), self.reader.day(row, "period_end", "tax_period_end")
        if start and end and start > end:
            self.limits.add(f"uae_corporate_tax_period_invalid: '{entity}' has a period that starts on {start} and ends on {end}, so it was not tested.")
            return start, end, False
        if start is None and end is not None:
            start = add_months(end, -12) + timedelta(days=1)
            self.limits.add(f"uae_corporate_tax_period_start_inferred: '{entity}' has no usable period start, so {start} was assumed, 12 months before the period end {end}."
                            " Give the real start date for a first, short or long period.")
        rates = self.rules["corporate_tax"]["rates"]
        if start is None:
            self.limits.add(f"uae_corporate_tax_period_unknown: '{entity}' has no usable period dates. The calculation assumes a tax period that started on or after"
                            f" {min(rate['effective_from'] for rate in rates)}, and no due date is given.")
        elif rule_on(rates, start) is None:
            self.limits.add(f"uae_corporate_tax_period_not_covered: '{entity}' has a period starting {start}. Corporate Tax applies to tax periods that start on or after"
                            f" {min(rate['effective_from'] for rate in rates)}, so no tax or due date was calculated for it.")
            return start, end, False
        if start and end is None:
            self.limits.add(f"uae_corporate_tax_due_date_not_calculated: '{entity}' has no usable period end, so no due date is given.")
        return start, end, True

    def tax_rule(self, name: str, start: date | None) -> dict[str, Any] | None:
        rows: list[dict[str, Any]] = self.rules["corporate_tax"][name]
        if start is not None:
            return rule_on(rows, start)
        return rows[0] if len(rows) == 1 else None

    def tax_figures(self, row: Row) -> tuple[Any, ...]:
        return (self.reader.money(row, "taxable_income", "net_profit"), self.reader.money(row, "ct_provision", "tax_provision"), self.reader.money(row, "revenue", "total_revenue"),
                self.reader.money(row, "highest_prior_period_revenue"), self.reader.money(row, "losses_brought_forward", "tax_losses_brought_forward"),
                token(first_supplied(row, "regime", "zone_type", "ct_regime")), yes_no(first_supplied(row, "small_business_relief", "sbr_election")))

    def tax_key(self, row: Row) -> tuple[Any, ...] | None:
        dates = self.reader.day(row, "period_start", "tax_period_start"), self.reader.day(row, "period_end", "tax_period_end")
        company = self.entities.key(row)
        return (company, *dates) if company and any(dates) else None

    def check_corporate_tax(self, rows: list[Row]) -> None:
        for row in settle_versions(rows, self.tax_key, self.tax_figures, self.limits, "uae_corporate_tax",
                                   lambda row: f"the Corporate Tax summary of '{self.company(row)}' for {self.reader.period(row, 'period_end', 'tax_period_end') or 'one period'}", self.same.record):
            entity = self.company(row) or f"unnamed company in {row_reference(row)}"
            start, end, applies = self.tax_period(row, entity)
            if not applies:
                continue
            due_rule = self.tax_rule("return_and_payment_months", start)
            if end and due_rule:
                self.obligations.append({"obligation": "Corporate Tax return and payment", "entity": entity, "period_start": str(start), "period_end": str(end),
                                         "due_date": str(add_months(end, due_rule["months"])), "basis": due_rule["citation"],
                                         "citations": [make_citation(row, f"period_end={end}")]})
            election = first_supplied(row, "small_business_relief", "sbr_election")
            if yes_no(election):
                if self.relief_stands(row, entity, end):
                    continue
            elif yes_no(election) is None and not is_blank_label(election):
                self.limits.add(f"uae_small_business_relief_label_unknown: '{entity}' has '{str(election).strip()}' as its Small Business Relief choice. Say yes or no. The calculation assumes no relief.")
            self.check_provision(row, entity, start)

    def relief_stands(self, row: Row, entity: str, end: date | None) -> bool:
        """Test the election. True means no reason was found to reject it, so no ordinary tax is calculated."""
        relief = self.rules["corporate_tax"]["small_business_relief"][0]
        cap = Decimal(relief["revenue_limit_aed"])
        revenue, highest = self.reader.money(row, "revenue", "total_revenue"), self.reader.money(row, "highest_prior_period_revenue")
        regime = token(first_supplied(row, "regime", "zone_type", "ct_regime"))
        reasons = []
        if revenue is not None and revenue > cap:
            reasons.append(f"revenue {self.aed(revenue)} is above {self.aed(cap)}")
        if highest is not None and highest > cap:
            reasons.append(f"an earlier period had revenue {self.aed(highest)}, above {self.aed(cap)}")
        if _is_qualifying(regime):
            reasons.append("a Qualifying Free Zone Person cannot use it")
        if end and end > date.fromisoformat(relief["effective_to"]):
            reasons.append(f"the period ends after {relief['effective_to']}")
        if reasons:
            self.findings.add("uae_small_business_relief_ineligible", "high", f"'{entity}' elected Small Business Relief, but {'; '.join(reasons)}.",
                              [(row, f"revenue={revenue}, regime={regime}")], ["Revenue may be stated on a different basis or period."], entity=entity)
            return False
        if revenue is None or highest is None or end is None:
            self.limits.add(f"uae_small_business_relief_unproven: for '{entity}' supply revenue, the highest earlier revenue and the period end.")
        if regime not in _MAINLAND:
            shown = f"is recorded as '{regime}'" if regime else "has no tax regime recorded"
            self.limits.add(f"uae_small_business_relief_regime_unclear: '{entity}' {shown}. Confirm it is not a Qualifying Free Zone Person, which cannot use Small Business Relief.")
        self.limits.add(f"uae_small_business_relief_conditions_not_tested: for '{entity}', this check did not test that it is a UAE resident or that it is outside a multinational group"
                        f" with revenue above AED {Decimal(relief['group_revenue_limit_aed']):,.0f}.")
        provision = self.reader.money(row, "ct_provision", "tax_provision")
        if provision is None:
            self.limits.add(f"uae_corporate_tax_provision_unknown: '{entity}' elected Small Business Relief and shows no provision figure.")
        elif abs(provision) > self.tolerance:
            self.findings.add("uae_small_business_relief_provision_conflict", "low",
                              f"'{entity}' elected Small Business Relief, which treats it as having no taxable income, but {self.aed(provision)} of Corporate Tax is recorded. Check which one is right.",
                              [(row, f"small_business_relief=yes, provision={provision}")],
                              ["The provision may belong to another period, or be kept in case the election is not made."], entity=entity, amount=abs(provision))
        return True

    def check_provision(self, row: Row, entity: str, start: date | None) -> None:
        income = self.reader.money(row, "taxable_income", "net_profit")
        regime = token(first_supplied(row, "regime", "zone_type", "ct_regime"))
        if income is None:
            self.limits.add(f"uae_corporate_tax_income_unknown: '{entity}' has no taxable income figure.")
            return
        if not regime:
            self.findings.add("uae_corporate_tax_scope_unknown", "low",
                              f"UAE entity '{entity}' lacks mainland vs. qualifying free-zone (DIFC/ADGM/QFZP) regime classification.",
                              [(row, f"taxable_income={income}")], ["Confirm FTA Corporate Tax registration and qualifying free-zone status."],
                              entity=entity, status="insufficient_evidence")
            return
        if regime not in _MAINLAND:
            self.limits.add(f"uae_corporate_tax_not_calculated: '{entity}' is recorded as '{regime}'. Free-zone and special regimes need a tax agent.")
            return
        rate, loss_cap = self.tax_rule("rates", start), self.tax_rule("loss_offset_cap", start)
        if rate is None or loss_cap is None:
            self.limits.add(f"uae_corporate_tax_rule_unknown: no single Corporate Tax rate could be chosen for '{entity}', so nothing was calculated.")
            return
        band, pct = Decimal(rate["nil_band_aed"]), Decimal(rate["rate_pct"])
        losses = self.reader.money(row, "losses_brought_forward", "tax_losses_brought_forward")
        chargeable, note = income, ""
        if losses is not None and losses < 0:
            self.limits.add(f"uae_corporate_tax_losses_sign: '{entity}' has earlier losses entered as {self.aed(losses)}. They were read as {self.aed(abs(losses))} of losses. Confirm that.")
        if losses and income > 0:
            used = min(abs(losses), income * Decimal(loss_cap["pct"]) / _HUNDRED)
            chargeable -= used
            note = f" after {self.aed(used)} of earlier losses"
        expected = quantize_money(max(chargeable - band, _ZERO_AMOUNT) * pct / _HUNDRED, self.currency)
        if losses is None and expected > 0:
            self.limits.add(f"uae_corporate_tax_losses_unknown: '{entity}' has no usable figure for earlier losses, so none were deducted.")
        provision = self.reader.money(row, "ct_provision", "tax_provision")
        if provision is None:
            self.limits.add(f"uae_corporate_tax_provision_unknown: '{entity}' shows no provision. The indicated tax is about {self.aed(expected)}.")
        elif negative_provision(self.findings, self.limits, row, kind="uae_corporate_tax_provision_gap", entity=entity, provision=provision, lowest=expected, highest=expected,
                                tolerance=self.tolerance, show=self.aed):
            return
        elif abs(expected - provision) > self.tolerance:
            alternatives = ["Tax adjustments, earlier losses, or a taxable income figure that is still accounting profit."]
            cap = Decimal(self.rules["corporate_tax"]["small_business_relief"][0]["revenue_limit_aed"])
            revenue = self.reader.money(row, "revenue", "total_revenue")
            if revenue is None or revenue <= cap:
                alternatives.append(f"Small Business Relief, if elected and revenue never exceeded AED {cap:,.0f}.")
            undated = "" if start else f" This assumes the tax period started on or after {rate['effective_from']}."
            self.findings.add(
                "uae_corporate_tax_provision_gap", "medium",
                f"Mainland UAE entity '{entity}' taxable income {self.aed(income)}{note} implies about {self.aed(expected)} of tax ({pct}% above AED {band:,.0f}) against {self.aed(provision)} recorded.{undated}",
                [(row, f"taxable_income={income}, provision={provision}")], alternatives, entity=entity, amount=abs(expected - provision))

    # Wages

    def people_by_card(self, rows: Iterable[Row]) -> dict[str, str]:
        """Link a labour card number to a staff number when some row carries both."""
        links: dict[str, set[str]] = defaultdict(set)
        for row in rows:
            staff, card = same_id(row.get("employee_id")), same_id(row.get("labour_card_no"))
            if staff and card and staff != card:
                links[card].add(staff)
        return {card: next(iter(staff)) for card, staff in links.items() if len(staff) == 1}

    def compare_wages(self, scope: Scope) -> None:
        whose = f" for '{scope.label}'" if scope.label else ""
        period = scope.period
        if not scope.left or not scope.right:
            missing = "WPS transfer" if scope.left else "payroll"
            self.limits.add(f"uae_wps_period_missing: no {missing} rows were loaded for {period}{whose}, so that period was not compared. Load them, or confirm that nothing was due or paid.")
            return
        owed_rows = [(row, self.reader.money(row, "net_pay", "net_salary", "amount")) for row in scope.left]
        paid_rows = [(row, self.reader.money(row, "paid_amount", "wps_amount", "amount")) for row in scope.right]
        if any(amount is None for _, amount in (*owed_rows, *paid_rows)):
            self.limits.add(f"uae_wps_amount_unknown: some {period} payroll or transfer rows{whose} have no amount, so the period was not compared.")
            return
        owed_lines, paid_lines = ([(row, amount or _ZERO_AMOUNT) for row, amount in rows] for rows in (owed_rows, paid_rows))
        cards = self.people_by_card([*scope.left, *scope.right])
        staff_numbers = {same_id(row.get("employee_id")) for row in scope.left} - {""}

        def person_of(row: Row) -> str:
            key = same_id(first_supplied(row, "employee_id", "labour_card_no"))
            return key if key in staff_numbers else cards.get(key, key)

        owed_people, paid_people = ({person_of(row) for row in rows} - {""} for rows in (scope.left, scope.right))
        both = owed_people & paid_people
        matched = len(both) * 2 >= min(len(owed_people), len(paid_people)) and bool(both)
        self.repeats.check_scope(scope)
        gross_gap = sum((amount for _, amount in owed_lines), _ZERO_AMOUNT) - sum((amount for _, amount in paid_lines), _ZERO_AMOUNT)
        settled = self.repeats.weigh(gross_gap, [("payroll", owed_lines), ("transfer", [(row, -amount) for row, amount in paid_lines])], self.tolerance,
                                     # A repeated row is judged against the pay of its own employee. People found in only one file are judged together.
                                     lambda row: person if matched and (person := person_of(row)) in both else "")
        if abs(gross_gap) > self.tolerance:
            self.repeats.ask("uae_wps_salary_mismatch", settled, f"{period} wages{whose}")
        for _, rows in settled.left_out:
            for row in rows:
                self.limits.row("uae_wps_repeated_rows", "payroll or transfer row(s) repeat another row, or are another version of it, and were not counted | Check whether the file was loaded twice or the payment was made twice.", row)
        ids = settled.ids
        owed_lines, paid_lines = [line for line in owed_lines if id(line[0]) not in ids], [line for line in paid_lines if id(line[0]) not in ids]

        def by_person(rows: list[tuple[Row, Decimal]]) -> dict[str, list[tuple[Row, Decimal]]]:
            people: dict[str, list[tuple[Row, Decimal]]] = defaultdict(list)
            for row, amount in rows:
                people[person_of(row)].append((row, amount))
            return people

        def total(rows: Iterable[tuple[Row, Decimal]]) -> Decimal:
            return sum((amount for _, amount in rows), _ZERO_AMOUNT)

        owed, paid = by_person(owed_lines), by_person(paid_lines)
        blank = len(owed.get("", [])) + len(paid.get("", []))
        if blank:
            alone = len(owed_people ^ paid_people)
            self.limits.add(f"uae_wps_employee_id_missing: {blank} {period} payroll or transfer row(s){whose} have no employee ID. Those rows were not compared by person"
                            + (f", and neither were {alone} ID(s) found in only one file." if alone else "."))
        if owed_people and paid_people and not matched:
            self.limits.add(f"uae_wps_employee_ids_do_not_match: only {len(both)} of {len(owed_people)} payroll IDs and {len(paid_people)} transfer IDs match for {period}{whose},"
                            " so pay was not compared by person. The files probably use different numbers. Add a labour_card_no column next to employee_id in the payroll file to link them.")
        for person, lines in (*owed.items(), *paid.items()):
            spellings = sorted({str(first_supplied(row, "employee_id", "labour_card_no") or "").strip().casefold() for row, _ in lines})
            if person and len({same_id(text) for text in spellings}) < len(spellings):
                self.limits.add(f"uae_wps_employee_id_spellings: IDs {', '.join(spellings)} in {period}{whose} were read as one person. Confirm that they are.")
        people = sorted(both if blank else owed_people | paid_people) if matched else []
        only_owed, only_paid = sorted(owed_people - paid_people), sorted(paid_people - owed_people)
        if people and not blank and only_owed and sorted(total(owed[person]) for person in only_owed) == sorted(total(paid[person]) for person in only_paid):
            # The same pay under other IDs is a question about the IDs, not an underpayment and an overpayment.
            people = [person for person in people if person in both]
            named = [", ".join(f"'{str(first_supplied(side[person][0][0], 'employee_id', 'labour_card_no')).strip()}'" for person in names[:10]) for side, names in ((owed, only_owed), (paid, only_paid))]
            self.findings.add(
                "uae_wps_employee_mismatch", "medium",
                f"UAE WPS {period}{whose}: payroll IDs {named[0]} have no transfer, and transfers to {named[1]} have no payroll row, but the amounts are the same."
                " The files may use different IDs for the same people. Check that each transfer reached the right person.",
                [(row, f"{word}={amount}") for word, side, names in (("net_pay", owed, only_owed), ("paid_amount", paid, only_paid)) for name in names for row, amount in side[name]],
                ["The transfers went to someone who is not on the payroll."], amount=None, period=period, status="insufficient_evidence", **({"entity": scope.label} if scope.label else {}))
        gaps = {person: total(owed.get(person, [])) - total(paid.get(person, [])) for person in people}
        gaps = {person: gap for person, gap in gaps.items() if abs(gap) > self.tolerance}
        under = sum((gap for gap in gaps.values() if gap > 0), _ZERO_AMOUNT)
        over = -sum((gap for gap in gaps.values() if gap < 0), _ZERO_AMOUNT)
        due_total = total(line for lines in owed.values() for line in lines)
        paid_total = total(line for lines in paid.values() for line in lines)
        difference = abs(due_total - paid_total)
        company: dict[str, Any] = {"entity": scope.label} if scope.label else {}

        def evidence(names: Iterable[str]) -> list[tuple[Row, str]]:
            return [(row, f"{word}={amount}") for name in names for word, side in (("net_pay", owed), ("paid_amount", paid)) for row, amount in side.get(name, [])]

        if difference > self.tolerance:
            exposure = max(difference, under, over)
            hidden = f" By person, {self.aed(under)} was underpaid and {self.aed(over)} overpaid." if exposure > difference else ""
            differing_first = [*gaps, *sorted({*owed, *paid} - set(gaps))]
            self.findings.add(
                "uae_wps_salary_mismatch", "high",
                f"UAE WPS {period}{whose}: approved net payroll {self.aed(due_total)} vs WPS transfer {self.aed(paid_total)}.{settled.note}{hidden}{self.wage_test(scope, owed, paid, due_total, matched and not blank)}",
                evidence(differing_first),
                ["Payroll outside WPS, such as some free zones, or a documented hold or lawful deduction."], period=period, amount=exposure, **company)
        # An underpayment and an overpayment can be one misdirected amount, so only the larger side is counted.
        counted_sign = 1 if under >= over else -1
        for person, gap in gaps.items():
            shown = str(first_supplied((owed.get(person) or paid[person])[0][0], "employee_id", "labour_card_no")).strip()
            left = f"net pay {self.aed(total(owed[person]))}" if person in owed else "no payroll row was found"
            right = f"transfer {self.aed(total(paid[person]))}" if person in paid else "no transfer row was found"
            counted = difference <= self.tolerance and (gap > 0) == (counted_sign > 0)
            self.findings.add("uae_wps_employee_mismatch", "high", f"UAE WPS {period}{whose}, employee '{shown}': {left} vs {right}.", evidence([person]),
                              ["A documented hold, lawful deduction, final settlement or an employee paid outside WPS."],
                              amount=abs(gap) if counted else None, period=period, employee_id=shown, **company)

    def wage_rule(self, period: str) -> tuple[dict[str, Any], date] | None:
        """Return the timing rule for a wage month and the date wages were due."""
        month = parse_month(period)
        rule = rule_on(self.rules["payroll"]["wage_protection"], date(*month, 1)) if month else None
        if month is None or rule is None:
            return None
        return rule, add_months(date(*month, 1), 1) + timedelta(days=rule["due_day_of_following_month"] - 1)

    def wage_test(self, scope: Scope, owed: dict[str, list[tuple[Row, Decimal]]], paid: dict[str, list[tuple[Row, Decimal]]], due_total: Decimal, matched: bool) -> str:
        """Describe the establishment test. Only on-time pay counts, up to what each person is owed."""
        found = self.wage_rule(scope.period)
        if found is None or due_total <= 0:
            return ""
        rule, due = found
        threshold = rule["establishment_threshold_pct"]
        source = f"The test is quoted from {rule['citation']}. Confirm the resolution, because this pack's author could not open it."
        dates = {id(row): self.reader.day(row, "transfer_date", "payment_date") for row in scope.right}
        if not matched or None in dates.values():
            reason = "some transfers have no usable date" if matched else "pay could not be matched person by person"
            return f" The {threshold}% establishment test was not tested, because {reason}. {source}"
        on_time = _ZERO_AMOUNT
        for person, lines in owed.items():
            arrived = sum((amount for row, amount in paid.get(person, []) if (sent := dates[id(row)]) and sent <= due), _ZERO_AMOUNT)
            on_time += max(min(arrived, sum((amount for _, amount in lines), _ZERO_AMOUNT)), _ZERO_AMOUNT)
        share = on_time / due_total * _HUNDRED
        word = "meets" if share >= Decimal(threshold) else "is below"
        return (f" Pay sent by {due}, counting no more than each person is owed, is {quantize_money(share, self.currency)}% of wages, which {word} the {threshold}% establishment test. {source}")

    def check_wage_timing(self, transfers: list[Row]) -> None:
        for row in self.same.current(transfers):
            period = self.reader.period(row, "period", "pay_period") or WHOLE_FILE
            found = self.wage_rule(period)
            if found is None:
                reason = "has no confirmed timing rule in this pack" if parse_month(period) else "is not a wage month this check can read"
                self.limits.add(f"uae_wps_timing_not_checked: {period} {reason}.")
                continue
            rule, due = found
            sent = self.reader.day(row, "transfer_date", "payment_date")
            if sent is None:
                self.limits.add(f"uae_wps_timing_not_checked: {period} has transfers with no usable date.")
            elif sent > due:
                company = self.company(row)
                fields: dict[str, Any] = {"entity": company} if company else {}
                self.findings.add(
                    "uae_wps_late_transfer", "medium",
                    f"UAE WPS {period}: transfer on {sent} is after {due}, the due date quoted from {rule['citation']}. Confirm the resolution, because this pack's author could not open it.",
                    [(row, f"transfer_date={sent}")], ["Bank processing time, an exempt employer, or a transfer correcting an earlier payment."],
                    period=period, **fields)

    # VAT registration

    def check_registration(self, revenue: list[Row], files: dict[str, list[Row]]) -> None:
        keys = [self.entities.key(row) for row in revenue]
        named = {key for key in keys if key}
        by_entity: dict[str, list[Row]] = defaultdict(list)
        for row, key in zip(revenue, keys):
            if key is None and len(named) > 1:
                self.limits.row("uae_vat_registration_company_unknown", "revenue row(s) name no company while others name several, so they were left out", row)
            else:
                by_entity[key or next(iter(named), "")].append(row)
        for key, rows in sorted(by_entity.items()):
            evidence = registration_evidence(
                self.entities, key, revenue=rows, returns=files["vat_return"], books=files["vat_books"], others=[*files["tax_summary"], *files["payroll_register"], *files["wps_transfers"]],
                own_fields=_OWN_TRN_FIELDS, plain_fields=_PLAIN_TRN_FIELDS, valid=is_valid_uae_trn, number_name="TRN", sales_vat=self.vat)
            self.check_registration_of(self.entities.label(key) or "This business", rows, evidence)

    def counted_supplies(self, row: Row) -> Decimal:
        """Return what a revenue row adds to taxable supplies. Exempt sales add nothing."""
        amount = self.reader.signed(row, self.reader.money(row, *_COLUMNS["revenue"].amounts[0]))
        return _ZERO_AMOUNT if amount is None or token(first_supplied(row, "vat_treatment", "supply_type")) in _NOT_CHARGED else amount

    def check_registration_of(self, entity: str, rows: list[Row], registration: RegistrationEvidence) -> None:
        amounts: dict[str, dict[int, list[tuple[Row, Decimal]]]] = {name: defaultdict(list) for name in ("taxable", "unclear", "repeated", "expenses")}
        months: set[int] = set()
        treatments: set[str] = set()
        limits = self.limits
        repeats, changes = self.same.uncertain(rows, self.counted_supplies, lambda row: (self.reader.month(row, *_COLUMNS["revenue"].period), _treatment(first_supplied(row, "vat_treatment", "supply_type"))))
        for row in rows:
            when = self.reader.month(row, "period", "month", "date", "invoice_date")
            amount, expense = (self.reader.signed(row, value) for value in (self.reader.money(row, "taxable_supplies", "net_amount", "amount"), self.reader.money(row, "taxable_expenses")))
            if when is None or amount is None:
                limits.row("uae_vat_registration_rows_skipped", f"'{entity}' revenue row(s) lack a readable month or an amount, so their sales were left out", row)
            if when is None:
                continue
            month = when[0] * 12 + when[1] - 1
            months.add(month)
            repeated = id(row) in repeats
            if repeated:
                limits.row("uae_vat_registration_repeated_rows", f"'{entity}' revenue row(s) repeat another row, or may be a second version of one, and were not added again | Check whether the file was loaded twice, with or without changes.", row)
            elif expense is not None:
                amounts["expenses"][month].append((row, expense))
            if amount is None:
                continue
            labels = {_category(row.get(name)) for name in ("category", "supply_category", "revenue_category", "asset_type", "record_type")}
            if labels & _CAPITAL_ASSETS or yes_no(row.get("capital_asset")):
                limits.row("uae_vat_registration_capital_assets", f"'{entity}' sale(s) of capital assets were left out, because they do not count towards the VAT registration limit", row)
                continue
            treatment = token(first_supplied(row, "vat_treatment", "supply_type"))
            if treatment in _NOT_CHARGED:
                continue
            counted = treatment in _STANDARD or _is_zero_rated(treatment) or treatment == "reverse_charge"
            if counted and not repeated:
                treatments.add(treatment)
            if not counted:
                limits.row("uae_vat_registration_treatment_unknown", f"'{entity}' revenue row(s) have no VAT treatment this check recognises, so they were not counted as taxable"
                           " | Mark each as standard, zero-rated, exempt or out of scope.", row, first_supplied(row, "vat_treatment", "supply_type"))
            amounts["repeated" if repeated else "taxable" if counted else "unclear"][month].append((row, amount))
        if not months:
            return

        def rule_at(month: int) -> dict[str, Any] | None:
            return rule_on(self.rules["vat"]["registration"], month_end(month // 12, month % 12 + 1))

        def lines(last: int, *names: str) -> list[tuple[Row, Decimal]]:
            span = (rule_at(last) or {"lookback_months": 0})["lookback_months"]
            return [line for name in names for month, found in sorted(amounts[name].items()) if last - span < month <= last for line in found]

        def window(last: int, *names: str) -> Decimal:
            return sum((amount for _, amount in lines(last, *names)), _ZERO_AMOUNT)

        def crossing(*names: str) -> int | None:
            return next((m for m in sorted(months) if (rule := rule_at(m)) and window(m, *names) > Decimal(rule["mandatory_aed"])), None)

        def evidence(last: int, *names: str) -> list[tuple[Row, str]]:
            return [(row, f"counted={amount}") for row, amount in lines(last, *names)]

        def label(month: int) -> str:
            return f"{month // 12}-{month % 12 + 1:02d}"

        for month in sorted(months):
            if rule_at(month) is None:
                limits.add(f"uae_vat_registration_month_not_covered: '{entity}' has revenue for {label(month)}, before the VAT registration rules in this pack.")
        latest = max(months)
        reg = rule_at(latest)
        if reg is None:
            return
        mandatory, voluntary = Decimal(reg["mandatory_aed"]), Decimal(reg["voluntary_aed"])
        crossed = crossing("taxable")
        trns = registration.numbers
        if registration.proof:
            self.check_registration_timing(entity, registration, crossed, evidence(crossed, "taxable") if crossed is not None else [], reg)
            return
        possible = crossing("taxable", "unclear", "repeated")
        if damaged := next((trn for trn in trns if lost_digits(trn)), None):
            passed = f" Taxable supplies passed the AED {mandatory:,.0f} registration limit in the 12 months to {label(crossed)}." if crossed is not None else ""
            limits.add(f"uae_trn_damaged: the TRN of '{entity}' reads '{damaged}'. A spreadsheet shortened it, so its last digits are lost and it could not be checked.{passed}"
                       " Whether the business must register was not concluded. Export the TRN column as text and run this again.")
            if any(first_supplied(row, "registration_date", "vat_registration_date") is not None for row in registration.rows):
                self.check_registration_timing(entity, registration, crossed, evidence(crossed, "taxable") if crossed is not None else [], reg)
            return
        if crossed is not None and registration.hints:
            self.findings.add(
                "uae_vat_registration_unclear", "medium",
                f"'{entity}' shows {self.aed(window(crossed, 'taxable'))} of taxable supplies in the 12 months to {label(crossed)}, above the AED {mandatory:,.0f} registration limit."
                f" The files do not say clearly whether it is already registered: {registration.told(registration.hints)}. If it is, add its TRN in an own_trn column of the revenue file and run this again."
                f" If it is not, an application is due within {reg['application_days']} days of having to register.",
                [*registration.hints, *evidence(crossed, "taxable")], ["The business is registered and its own TRN is not in these files."], entity=entity, status="insufficient_evidence")
        elif crossed is not None:
            on_record = f"The TRN on record ('{trns[0]}') is not in the expected format of 15 digits starting with 100." if trns else "No TRN is on record in the files loaded."
            zero_only = " All of these supplies are recorded as zero-rated. The FTA can except such a business from registering, if it asks (Article 15)." if all(map(_is_zero_rated, treatments)) else ""
            self.findings.add(
                "uae_vat_registration_required", "high",
                f"'{entity}' shows {self.aed(window(crossed, 'taxable'))} of taxable supplies in the 12 months to {label(crossed)}, above the AED {mandatory:,.0f} registration limit. {on_record}"
                f" If the figures are right, an application is due within {reg['application_days']} days of having to register.{zero_only}",
                evidence(crossed, "taxable"),
                ["The entity is registered but its TRN is missing or mistyped here.", "Some rows are exempt supplies, repeated rows, or sales of capital assets, which Article 20 leaves out.",
                 "The business makes only zero-rated supplies and has asked the FTA for an exception under Article 15."], entity=entity)
        elif possible is not None:
            question, severity = registration_question(window(possible, "unclear"), window(possible, "repeated"), changes, self.aed)
            self.findings.add(
                "uae_vat_registration_unclear", severity,
                f"'{entity}' may have crossed AED {mandatory:,.0f} in the 12 months to {label(possible)}. {question}",
                evidence(possible, "taxable", "unclear", "repeated"), ["Some of this revenue may be exempt, out of scope or loaded twice."], entity=entity, status="insufficient_evidence")
        else:
            sales, costs = window(latest, "taxable"), window(latest, "expenses")
            routes = [text for text, passed in ((f"{self.aed(sales)} of taxable supplies", sales > voluntary), (f"{self.aed(costs)} of taxable expenses", costs > voluntary)) if passed]
            if routes:
                self.findings.add(
                    "uae_vat_voluntary_registration_available", "low",
                    f"'{entity}' shows {' and '.join(routes)} in the 12 months to {label(latest)}. It may register voluntarily when either passes AED {voluntary:,.0f}, and must register when taxable supplies pass AED {mandatory:,.0f}.",
                    evidence(latest, *(name for name, passed in (("taxable", sales > voluntary), ("expenses", costs > voluntary)) if passed)),
                    ["Registration may not suit a business whose customers cannot recover VAT."], entity=entity)
            elif not amounts["expenses"]:
                limits.add(f"uae_vat_registration_expenses_not_checked: '{entity}' may also register voluntarily if its taxable expenses passed AED {voluntary:,.0f} in 12 months. Add taxable_expenses to test that.")
        if crossed is None:
            if any(latest - offset not in months for offset in range(reg["lookback_months"])):
                limits.add(f"uae_vat_registration_history_short: '{entity}' has fewer than 12 consecutive months, so staying under the limit is not proven.")
            limits.add(f"uae_vat_registration_forecast: check whether '{entity}' expects to pass AED {mandatory:,.0f} in the next {reg['forward_days']} days, and include imports and related-party supplies.")

    def check_registration_timing(self, entity: str, registration: RegistrationEvidence, crossed: int | None, evidence: list[tuple[Row, str]], reg: dict[str, Any]) -> None:
        """A registered business may still owe VAT on supplies made before it registered."""
        dated = [(day, row) for row in registration.rows if (day := self.reader.day(row, "registration_date", "vat_registration_date"))]
        if not dated:
            shown = registration.told(registration.proof)
            wrong = "" if any(map(is_valid_uae_trn, registration.numbers)) or not registration.numbers else f" The TRN on record ('{registration.numbers[0]}') is not in the expected format, so correct it."
            self.limits.add(f"uae_vat_registration_timing_not_checked: '{entity}' appears to be registered for VAT ({shown}), so the registration limit was not reported.{wrong} Whether it registered in time was not checked."
                            " Add registration_date to test that.")
            return
        registered, source = min(dated, key=lambda item: item[0])
        if crossed is None:
            return
        passed = month_end(crossed // 12, crossed % 12 + 1)
        if registered > passed + timedelta(days=reg["application_days"]):
            self.findings.add(
                "uae_vat_registration_possibly_late", "medium",
                f"'{entity}' passed the AED {Decimal(reg['mandatory_aed']):,.0f} VAT registration limit in the 12 months to {passed}, but its registration is dated {registered}."
                " A business that registers late must account for VAT on earlier taxable supplies. Check the effective date on the VAT certificate.",
                [(source, f"registration_date={registered}"), *evidence],
                ["The date shown may be the approval date and not the effective date, or some supplies are exempt."], entity=entity)


def _is_qualifying(regime: str) -> bool:
    """Match 'QFZP (DMCC)' and 'Qualifying Free Zone Person', but not 'non-qualifying free zone'."""
    if re.search(r"(?:^|_)(?:non|not)_", regime + "_"):
        return False
    return "qfzp" in regime.split("_") or "qualifying_free_zone" in regime or "qualifying_freezone" in regime


def check_uae_statutory_audit(
    *,
    vat_books: list[dict[str, Any]] | None = None,
    vat_return: list[dict[str, Any]] | None = None,
    tax_summary: list[dict[str, Any]] | None = None,
    payroll_register: list[dict[str, Any]] | None = None,
    wps_transfers: list[dict[str, Any]] | None = None,
    revenue: list[dict[str, Any]] | None = None,
    default_currency: str = "AED",
    tolerance: Decimal | str = Decimal("1.00"),
    date_format: str = ISO_DATE,
) -> dict[str, Any]:
    """Run UAE TRN, VAT, VAT registration, Corporate Tax and WPS payroll screens.

    Dated amounts and rates come from references/uae-statutory-rules.json. Missing
    figures stay unknown and are reported as coverage limits.
    """
    rules = load_uae_rules()
    tol = parse_optional_decimal(tolerance, "tolerance", default=Decimal("1.00"))
    cur_hint = (default_currency or "AED").strip().upper()
    supplied = {"vat_books": vat_books, "vat_return": vat_return, "tax_summary": tax_summary, "payroll_register": payroll_register, "wps_transfers": wps_transfers, "revenue": revenue}
    # Each row is its own object, because repeated rows are told apart by identity.
    files = {name: [dict(row) for row in rows or []] for name, rows in supplied.items()}
    vat_books, vat_return, tax_summary, payroll_register, wps_transfers, revenue = files.values()
    all_rows = [row for rows in files.values() for row in rows]
    cur = require_single_currency(all_rows, default_currency=cur_hint) if all_rows else cur_hint
    if all_rows and cur != "AED":
        raise FinDataError("UAE limits are set in AED. Convert the records to AED on a documented basis before this check.")

    limits = Limitations()
    reader = RecordReader("uae", cur, limits, date_format)
    entities = EntityIndex(all_rows)
    findings = FindingsBuilder("UAE", "AE", cur)
    same = SameRows(reader, entities, {name: (rows, _COLUMNS[name]) for name, rows in files.items()})
    repeats = RepeatedFiles(findings, same, lambda value: fmt_report_amount(value, cur),
                            {"transfer": lambda row: f"employee '{str(first_supplied(row, 'employee_id', 'labour_card_no') or '?').strip()}'"})
    audit = _Audit(rules, cur, tol, reader, findings, limits, entities, QuestionedVat(findings), same, repeats)
    alike = entities.similar_names()
    if alike:
        shown = "; ".join(f"'{left}' and '{right}'" for left, right in alike[:5]) + (f"; and {len(alike) - 5} more" if len(alike) > 5 else "")
        limits.add(f"uae_similar_company_names: these were treated as different companies: {shown}. If any pair is one company, give both the same entity_id and run this again.")

    if vat_books:
        audit.check_vat_books(vat_books)
    if vat_books and vat_return:
        for scope in pair_scopes(vat_books, vat_return, entities=entities, reader=reader, topic="VAT return",
                                 period_fields=("period", "vat_period"), registration_fields=_REGISTRATION_FIELDS):
            audit.compare_vat_return(scope)
    elif vat_books or vat_return:
        limits.add("uae_vat_return_reconciliation_skipped: provide both --vat-books and --vat-return.")
    if vat_return:
        audit.check_return_dates(vat_return)
    if tax_summary:
        audit.check_corporate_tax(tax_summary)
    if payroll_register and wps_transfers:
        for scope in pair_scopes(payroll_register, wps_transfers, entities=entities, reader=reader, topic="wage", period_fields=("period", "pay_period")):
            audit.compare_wages(scope)
    elif payroll_register or wps_transfers:
        limits.add("uae_wps_reconciliation_skipped: provide both --payroll-register and --wps-transfers.")
    if wps_transfers:
        audit.check_wage_timing(wps_transfers)
    if revenue:
        audit.check_registration(revenue, files)
    repeats.report()

    return make_check_result(
        check_name="uae_audit",
        parameters={"default_currency": cur, "tolerance": str(tol), "date_format": date_format},
        input_summary={name: len(rows) for name, rows in files.items()},
        findings=audit.findings.findings,
        lookalikes_filtered=[],
        coverage_limitations=[dict(item) for item in limits.as_list()],
        untrusted_text_warnings=[],
        extra={
            "jurisdiction": "AE", "review_status": REVIEW_STATUS, "rules_verified_on": rules["last_verified"],
            "obligations": audit.obligations, "upcoming_rules": rules["upcoming"], "not_covered": rules["not_covered"],
        },
    )
