"""Composable jurisdiction resolution and isolation helpers (IN, UK, UAE, US).

Rules:
1. Never infer statutory jurisdiction from currency or practitioner location alone.
2. Activate a jurisdiction only from explicit profile/CLI configuration or
   explicit entity/tax-registration proof in authorized records.
3. Keep each jurisdiction's checks independent so one jurisdiction never blocks
   or contaminates another.
"""

from __future__ import annotations

import os
import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from checks.statutory_common import SIDE_FIELDS, trade_side
from finmath import FinDataError, first_supplied, parse_decimal

SUPPORTED_JURISDICTIONS: tuple[str, ...] = ("IN", "UK", "AE", "US")

_ALIASES: dict[str, str] = {
    "IN": "IN",
    "IND": "IN",
    "INDIA": "IN",
    "UK": "UK",
    "GB": "UK",
    "GBR": "UK",
    "UNITED KINGDOM": "UK",
    "AE": "AE",
    "ARE": "AE",
    "UAE": "AE",
    "UNITED ARAB EMIRATES": "AE",
    "US": "US",
    "USA": "US",
    "U.S.": "US",
    "U.S.A.": "US",
    "UNITED STATES": "US",
    "UNITED STATES OF AMERICA": "US",
}

_DEFAULT_CURRENCY: dict[str, str] = {
    "IN": "INR",
    "UK": "GBP",
    "AE": "AED",
    "US": "USD",
}

_JURISDICTION_CHECKS: dict[str, dict[str, Any]] = {
    "IN": {
        "name": "India",
        "default_currency": "INR",
        "review_status": "validated_baseline",
        "commands": ["gst-itc", "tax-crossfile", "statutory-audit", "payroll"],
        "reference": "references/india-statutory-guardrails.md",
    },
    "UK": {
        "name": "United Kingdom",
        "default_currency": "GBP",
        "review_status": "unvalidated_pending_practitioner_review",
        "commands": ["uk-audit"],
        "reference": "references/jurisdiction-packs.md",
    },
    "AE": {
        "name": "United Arab Emirates",
        "default_currency": "AED",
        "review_status": "unvalidated_pending_practitioner_review",
        "commands": ["uae-audit"],
        "reference": "references/jurisdiction-packs.md",
    },
    "US": {
        "name": "United States",
        "default_currency": "USD",
        "review_status": "unvalidated_pending_practitioner_review",
        "commands": ["us-audit"],
        "reference": "references/jurisdiction-packs.md",
    },
}

_GB_VAT_RE = re.compile(r"^GB(?:\d{9}|\d{12}|GD\d{3}|HA\d{3})$", re.IGNORECASE)
_IN_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", re.IGNORECASE)
_AE_TRN_RE = re.compile(r"^100\d{12}$")
_US_EIN_RE = re.compile(r"^\d{2}-\d{7}$")


def normalize_jurisdiction(value: str) -> str:
    """Normalize a jurisdiction code or country name to IN, UK, AE, or US."""
    token = str(value or "").strip().upper()
    if token not in _ALIASES:
        supported = ", ".join(SUPPORTED_JURISDICTIONS)
        raise ValueError(f"Unsupported jurisdiction '{value}'. Expected one of: {supported}.")
    return _ALIASES[token]


_SCOPE_FIELDS = {
    "entity_id": ("entity_id", "legal_entity_id"),
    "jurisdiction": ("jurisdiction", "entity_jurisdiction", "tax_jurisdiction"),
    "currency": ("currency", "currency_code", "ccy"),
    "period": ("period", "reporting_period", "filing_period", "vat_period", "pay_period", "tax_month"),
    "registration_id": ("registration_id", "filing_registration_id", "vat_registration_id", "sales_tax_registration_id"),
}


def _scope_value(field: str, value: str) -> str:
    if field == "jurisdiction":
        token = value.upper()
        # A group can include a country outside the installed statutory packs.
        return _ALIASES.get(token, token) if re.fullmatch(r"[A-Z]{2}", token) else normalize_jurisdiction(value)
    if field == "currency":
        value = value.upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError("Scope currency must be a three-letter code.")
    return value


def recorded_scope_values(row: dict[str, Any], field: str) -> set[str]:
    """Read only declared scope fields, including aliases. Keep conflicting values visible."""
    return {_scope_value(field, str(row[key]).strip()) for key in _SCOPE_FIELDS[field]
            if row.get(key) is not None and str(row[key]).strip()}


def normalize_review_scope(raw: Any) -> dict[str, str]:
    """Validate an explicit scope that can travel with a check result and finding."""
    required = {"entity_id", "jurisdiction", "currency", "period"}
    if not isinstance(raw, dict) or not required <= raw.keys() or raw.keys() - _SCOPE_FIELDS.keys():
        raise FinDataError("Supply entity_id, jurisdiction, currency and period in the review scope, with registration_id if needed.")
    scope = {}
    for name, value in raw.items():
        if not isinstance(value, str) or not value.strip() or len(value) > 160 or any(ord(char) < 32 for char in value):
            raise FinDataError(f"Invalid review scope field '{name}'.")
        try:
            scope[name] = _scope_value(name, value.strip())
        except ValueError as exc:
            raise FinDataError(str(exc)) from exc
    return scope


def review_scope_match(row: dict[str, Any], wanted: dict[str, str]) -> str:
    """Use only explicit source fields. Conflicting or missing fields never establish membership."""
    incomplete = False
    for field, expected in wanted.items():
        actual = set()
        for key in _SCOPE_FIELDS[field]:
            value = str(row.get(key) or "").strip()
            if value:
                try:
                    actual.add(_scope_value(field, value))
                except ValueError:
                    incomplete = True
        if len(actual) > 1:
            incomplete = True
        elif actual and expected not in actual:
            return "outside_scope"
        elif not actual:
            incomplete = True
    return "scope_unverified" if incomplete else "included"


def review_jurisdiction_match(row: dict[str, Any], wanted: str, *, declared: str = "") -> str:
    """Apply an explicitly declared review country to unlabelled rows only."""
    if declared and _scope_value("jurisdiction", declared) != wanted:
        return "outside_scope"
    if declared and not any(str(row.get(key) or "").strip() for key in _SCOPE_FIELDS["jurisdiction"]):
        return "included"
    return review_scope_match(row, {"jurisdiction": wanted})


def normalize_jurisdiction_list(values: list[str] | tuple[str, ...] | str | None) -> list[str]:
    """Parse and deduplicate a list or comma-separated string of jurisdictions."""
    if values is None:
        return []
    raw_items = [values] if isinstance(values, str) else list(values)
    result: list[str] = []
    for item in raw_items:
        for part in str(item or "").split(","):
            cleaned = part.strip()
            if not cleaned:
                continue
            code = normalize_jurisdiction(cleaned)
            if code not in result:
                result.append(code)
    return result


def detect_jurisdiction_proofs(records: list[dict[str, Any]] | None) -> dict[str, list[str]]:
    """Detect explicit jurisdiction proof from record fields (never from currency alone)."""
    proofs: dict[str, list[str]] = {}
    if not records:
        return proofs

    def _add(code: str, reason: str) -> None:
        bucket = proofs.setdefault(code, [])
        if reason not in bucket:
            bucket.append(reason)

    for row in records:
        if not isinstance(row, dict):
            continue
        for key in ("jurisdiction", "country", "entity_jurisdiction", "tax_jurisdiction"):
            val = str(row.get(key) or "").strip()
            if val and val.upper() in _ALIASES:
                _add(_ALIASES[val.upper()], f"{key}={val}")

        for key in ("gstin", "vendor_gstin", "company_gstin"):
            val = str(row.get(key) or "").strip()
            if val and _IN_GSTIN_RE.match(val):
                _add("IN", f"valid_gstin_pattern:{key}")

        for key in ("vat_number", "uk_vat_number", "gb_vat"):
            val = str(row.get(key) or "").strip().replace(" ", "")
            if val and _GB_VAT_RE.match(val):
                _add("UK", f"gb_vat_pattern:{key}")

        for key in ("trn", "uae_trn", "tax_registration_number"):
            val = str(row.get(key) or "").strip().replace(" ", "")
            if val and _AE_TRN_RE.match(val):
                _add("AE", f"uae_trn_pattern:{key}")

        for key in ("ein", "us_ein", "w9_on_file", "form_1099"):
            val = str(row.get(key) or "").strip()
            if val and (key != "ein" or _US_EIN_RE.match(val)):
                _add("US", f"us_tax_field:{key}")

    return proofs


def resolve_active_jurisdictions(
    *,
    profile: dict[str, Any] | None = None,
    explicit: list[str] | tuple[str, ...] | str | None = None,
    records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve active jurisdictions and build a composable, isolated execution plan."""
    configured = normalize_jurisdiction_list(explicit)
    if not configured and profile:
        configured = normalize_jurisdiction_list(profile.get("jurisdictions"))
        for ent in profile.get("entities") or []:
            if isinstance(ent, dict) and ent.get("jurisdiction"):
                code = normalize_jurisdiction(str(ent["jurisdiction"]))
                if code not in configured:
                    configured.append(code)

    proofs = detect_jurisdiction_proofs(records)
    active = list(configured)
    for code in proofs:
        if code not in active:
            active.append(code)

    plan = {
        code: {
            "jurisdiction": code,
            **_JURISDICTION_CHECKS[code],
            "proofs": proofs.get(code, ["configured_in_profile_or_cli"]),
        }
        for code in active
    }
    return {
        "active_jurisdictions": active,
        "universal_only": len(active) == 0,
        "proofs": proofs,
        "plan": plan,
    }


_DiscoveryRoute = tuple[str, tuple[str, ...], tuple[tuple[str, tuple[str, ...]], ...], str]

_US_DISCOVERY_ROUTES: dict[str, _DiscoveryRoute] = {
    "contractors": (
        "us-audit contractor payment screen", ("contractor_payments", "vendor_master_or_w9"),
        (("us-audit", ("--vendor-payments", "--vendors")),),
        "Confirm the paying entity, tax year, payee, and payment method before reviewing W-9 or 1099 records.",
    ),
    "sales-tax": (
        "us-audit state sales-tax tie-out", ("sales_tax_books", "sales_tax_returns"),
        (("us-audit", ("--sales-tax-books", "--sales-tax-returns")),),
        "Compare one filing entity, registration and return period at a time. Confirm which tax amount the return reports.",
    ),
    "payroll": (
        "us-audit payroll deposit tie-out", ("payroll_register", "form_941_deposits"),
        (("us-audit", ("--payroll-register", "--form-941-payments")),),
        "Confirm the employer and liability period, including employer and employee taxes. A deposit date alone cannot establish the liability period.",
    ),
    "form-941-returns": (
        "us-audit payroll to Form 941 return tie-out", ("payroll_register", "form_941_returns"),
        (("us-audit", ("--payroll-register", "--form-941-returns")),),
        "Compare total tax on each filed Form 941 with payroll for the same employer and quarter. Add the filing date to test lateness. Earlier wages in the year settle the yearly limits.",
    ),
    "corporate-tax": (
        "us-audit C corporation federal tax estimate", ("us_tax_summary",), (("us-audit", ("--tax-summary",)),),
        "Confirm that the company is taxed as a C corporation, and give taxable income and the tax year dates. Book profit is not taxable income.",
    ),
    "mileage": (
        "us-audit business mileage at the IRS rate", ("mileage_log",), (("us-audit", ("--mileage",)),),
        "Give the date, miles and business purpose of each trip, because the rate depends on the trip date and commuting does not count.",
    ),
}
_UNIVERSAL_DISCOVERY_ROUTES: dict[str, _DiscoveryRoute] = {
    "bank": (
        "universal bank activity screen", ("bank_activity",), (("bank-activity", ("--input",)),),
        "Check posted activity for one account and period. Confirm amount direction from the statement without requiring a minimum company size.",
    ),
    "invoices": (
        "universal invoice and bill screen", ("invoices_or_bills",), (("duplicates", ("--input",)),),
        "Check for repeated bills after mapping the invoice ID, posting date, amount, currency, and counterparty.",
    ),
    "ledger": (
        "universal ledger screen", ("general_ledger",),
        (("controller", ("--trial-balance",)), ("forensics", ("--journals",))),
        "Use controller for a trial balance or forensics for detailed journal entries with entry IDs.",
    ),
    "balance-sheet": (
        "universal balance sheet screen", ("balance_sheet",), (("controller", ("--balance-sheet",)),),
        "Map the stated assets, liabilities and equity for one reporting date, preserving signs and units.",
    ),
}

_COUNTRY_DISCOVERY_ROUTES: dict[str, dict[str, _DiscoveryRoute]] = {
    "IN": {
        "gst": ("India purchase register to GSTR-2B", ("india_gst_books", "india_gstr2b"),
                (("gst-itc", ("--books", "--gstr2b")),),
                "Confirm the recipient GST registration and return period, then use the original GSTR-2B or its mapped export."),
        "payroll": ("India payroll deductions to statutory remittance", ("india_payroll_register", "india_payroll_challans"),
                    (("payroll", ("--payroll-register", "--challans")),),
                    "Confirm the employer and pay period. Run the shared payroll check in Indian scope."),
    },
    "UK": {
        "vat": ("UK VAT books-to-return tie-out", ("uk_vat_books", "uk_vat_return"),
                (("uk-audit", ("--vat-books", "--vat-return")),),
                "Confirm the legal entity, VAT registration and filing period before comparing Boxes 1, 4, 6 and 7 with the books."),
        "payroll": ("UK PAYE/RTI remittance tie-out", ("uk_payroll_register", "uk_rti_remittances"),
                    (("uk-audit", ("--payroll-register", "--rti-remittances")),),
                    "Confirm the employer and tax month, including both employee and employer liabilities. The payroll register alone also tests employer National Insurance, minimum wage and pension minimums."),
        "vat-invoices": ("UK VAT invoice screen", ("uk_vat_books",), (("uk-audit", ("--vat-books",)),),
                         "Inspect invoice VAT and obtain the filed return separately for a tie-out."),
        "dormancy": ("UK dormant-entity activity screen", ("uk_dormant_entities",),
                     (("uk-audit", ("--dormant-entities",)),),
                     "Confirm the dormancy declaration and the activity period before reviewing transactions."),
        "vat-registration": ("UK VAT registration limit screen", ("uk_revenue",), (("uk-audit", ("--revenue",)),),
                             "Give taxable sales for each of the last 12 months or more, with the VAT treatment of each line and any registration date."),
        "corporation-tax": ("UK Corporation Tax estimate and dates", ("uk_tax_summary",), (("uk-audit", ("--tax-summary",)),),
                            "Give the final taxable profits, the period dates and the number of associated companies. Accounting profit is not taxable profit."),
    },
    "AE": {
        "vat": ("UAE VAT 201 books-to-return tie-out", ("uae_vat_books", "uae_vat_return"),
                (("uae-audit", ("--vat-books", "--vat-return")),),
                "Confirm the legal entity, TRN and filing period before comparing books and return."),
        "payroll": ("UAE WPS payroll tie-out", ("uae_payroll_register", "uae_wps_transfers"),
                    (("uae-audit", ("--payroll-register", "--wps-transfers")),),
                    "Confirm the employer, WPS applicability and pay period before comparing transfers."),
        "vat-invoices": ("UAE VAT invoice screen", ("uae_vat_books",), (("uae-audit", ("--vat-books",)),),
                         "Inspect invoice VAT and obtain the filed VAT 201 separately for a tie-out."),
        "corporate-tax": ("UAE corporate-tax scope screen", ("uae_tax_summary",),
                          (("uae-audit", ("--tax-summary",)),),
                          "Confirm the entity's tax regime, relevant period and taxable income basis."),
        "vat-registration": ("UAE VAT registration limit screen", ("uae_revenue",), (("uae-audit", ("--revenue",)),),
                             "Give taxable supplies for each of the last 12 months or more, with the VAT treatment of each line, taxable expenses and any registration date."),
    },
    "US": _US_DISCOVERY_ROUTES,
}
DISCOVERY_FOCUSES = {
    country: ("general", *routes, *_UNIVERSAL_DISCOVERY_ROUTES)
    for country, routes in _COUNTRY_DISCOVERY_ROUTES.items()
}
US_DISCOVERY_FOCUSES = DISCOVERY_FOCUSES["US"]

_CONTRACTOR_PARTY = ("contractor", "contractor_id", "contractor_name")
_PAYMENT_PARTY = ("vendor_id", "vendor_name", "payee_name", "supplier", "supplier_name", *_CONTRACTOR_PARTY)
_PARTY = (*_PAYMENT_PARTY, "merchant", "name", "business_name")
_AMOUNT = (
    "paid_amount", "contractor_payment_amount", "amount", "total", "total_amount", "transaction_amount",
    "net_amount", "gross_amount",
)
_POSTING_DATE = ("date", "transaction_date", "posted_date", "post_date", "postdate", "posting_date", "payment_date")
_PERIOD = ("reporting_period", "filing_period", "tax_period", "period", "quarter")
_STATE = ("state", "jurisdiction_state", "tax_state", "ship_to_state")
_DEBIT = ("debit", "debits", "debit_amount", "withdrawal", "withdrawals", "withdrawal_amount", "money_out", "outflow")
_CREDIT = ("credit", "credits", "credit_amount", "deposit", "deposits", "deposit_amount", "money_in", "inflow")
_941_AMOUNTS = (
    "eftps_amount", "eftps_payment", "eftps_deposit", "form_941_amount", "form_941_payment",
    "form_941_deposit", "tax_deposit_amount", "employment_tax_deposit", "federal_tax_deposit", "irs_tax_payment",
)
_941_TYPES = {"941", "form 941", "irs form 941", "eftps", "employment tax", "federal employment tax", "payroll tax"}
_DISCOVERY_PERIODS = {
    "india_payroll_register": ("pay_period", *_PERIOD),
    "india_payroll_challans": ("pay_period", "tax_month", *_PERIOD),
    "payroll_register": (*_PERIOD, "pay_period"),
    "form_941_deposits": (*_PERIOD, "liability_period", "pay_period"),
    "form_941_returns": (*_PERIOD, "liability_period", "pay_period"),
    "uk_vat_books": ("period", "vat_period", *_PERIOD),
    "uk_vat_return": ("period", "vat_period", *_PERIOD),
    "uae_vat_books": ("period", "vat_period", *_PERIOD),
    "uae_vat_return": ("period", "vat_period", *_PERIOD),
    "uk_payroll_register": ("period", "tax_month", "pay_period", *_PERIOD),
    "uk_rti_remittances": ("period", "tax_month", "pay_period", *_PERIOD),
    "uae_payroll_register": ("period", "pay_period", *_PERIOD),
    "uae_wps_transfers": ("period", "pay_period", *_PERIOD),
}


def _discovery_fields(row: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, value in row.items():
        if value is not None and (not isinstance(value, str) or value.strip()):
            # 'VAT Amount (AED)' is the VAT amount.
            header = re.sub(r"[^a-z0-9]+", "_", re.sub(r"\s*\([A-Z]{3}\)\s*$", "", str(key)).lower()).strip("_")
            fields.setdefault(header, value)
    return fields


def _has_money(fields: dict[str, Any], *aliases: str) -> bool:
    value = first_supplied(fields, *aliases)
    if value is None:
        return False
    try:
        parse_decimal(value)
    except (FinDataError, TypeError):
        return False
    return True

def _generic_discovery_types(fields: dict[str, Any]) -> tuple[bool, bool, bool]:
    def has(*keys: str) -> bool:
        return any(key in fields for key in keys)

    billed = has(
        "invoice", "invoice_id", "invoice_no", "invoice_number", "bill", "bill_id", "bill_number",
        "bill_no", "bill_num", "bill_reference", "bill_ref", "receipt_number",
    ) and _has_money(fields, *_AMOUNT)
    ledger = has("account", "account_name", "account_code", "gl_account", "gl_code", "ledger") and any(
        _has_money(fields, *keys) for keys in (
            ("debit", "debit_amount"), ("credit", "credit_amount"), ("balance", "ending_balance", "closing_balance"),
        )
    )
    posted = has(*_POSTING_DATE) and has(
        "description", "memo", "merchant", "payee", "counterparty", "transaction_type", "bank_account_id",
    ) and any(_has_money(fields, *keys) for keys in (_AMOUNT, _DEBIT, _CREDIT))
    return billed, ledger, posted


def _us_evidence_types(fields: dict[str, Any]) -> list[str]:
    def has(*aliases: str) -> bool:
        return any(alias in fields for alias in aliases)

    def has_money(*aliases: str) -> bool:
        return _has_money(fields, *aliases)

    has_party = has(*_PARTY)
    vendor = has_party and has(
        "ein", "us_ein", "w9_on_file", "entity_type", "tax_classification", "tin", "w_9", "w9",
    )
    billed, ledger, posted = _generic_discovery_types(fields)
    returns = has(*_STATE) and has_money("tax_reported", "sales_tax_due", "tax_remitted", "return_tax_amount")
    books = has(*_STATE) and (
        has_money("sales_tax_collected", "sales_tax", "tax_collected")
        or (billed and has_money("tax_amount") and not returns)
    )
    payroll = has(*_PERIOD, *_POSTING_DATE, "pay_date", "pay_period") and has_money(
        "federal_tax", "federal_income_tax", "fit_withheld", "federal_withholding", "employee_fica", "ee_fica"
    )
    tax_type = re.sub(r"[^a-z0-9]+", " ", str(fields.get("tax_type", "")).lower()).strip()
    identified_941 = tax_type in _941_TYPES if tax_type else has(*_941_AMOUNTS, "eftps", "form_941", "tax_deposit")
    deposit = (
        identified_941 and has_money(*_941_AMOUNTS, *_AMOUNT)
        and (has("deposit_date", "payment_date") or (has(*_PERIOD, "pay_period") and has(*_941_AMOUNTS)))
    )
    form = re.sub(r"[^a-z0-9]+", " ", str(first_supplied(fields, "form", "form_type", "return_type") or "")).strip().removeprefix("irs ").removeprefix("form ")
    form_941 = has(*_PERIOD, "liability_period") and (
        has_money("total_tax_after_adjustments", "line_12") or ((form == "941" or identified_941) and has_money("total_tax"))
    )
    deposit = deposit and not form_941
    tax_summary = has_money("taxable_income")
    vendor = vendor and not tax_summary
    mileage = has("trip_date", "date") and has_money("miles", "business_miles")
    # Give a recognized specific report precedence over generic transaction columns.
    specific = payroll or deposit or returns or books or form_941 or tax_summary or mileage
    bank = posted and not (billed or ledger or specific)
    payment_party = has(*_PAYMENT_PARTY) or (
        has_party and has("paid_amount", "contractor_payment_amount", "payment_id", "payment_date", "pay_date")
    )
    payment = payment_party and has_money(*_AMOUNT) and not (bank or billed or ledger or specific)
    payment = payment or (
        bank and has("vendor_id", *_CONTRACTOR_PARTY) and has_money("paid_amount", "contractor_payment_amount")
    )
    return [kind for kind, recognized in (
        ("vendor_master_or_w9", vendor), ("contractor_payments", payment),
        ("sales_tax_books", books), ("sales_tax_returns", returns),
        ("payroll_register", payroll), ("form_941_deposits", deposit), ("form_941_returns", form_941),
        ("us_tax_summary", tax_summary), ("mileage_log", mileage),
        ("bank_activity", bank), ("invoices_or_bills", billed), ("general_ledger", ledger),
    ) if recognized]


_UK_VAT_BOXES = ("box1_output_vat", "box4_input_vat", "box1", "box4", "box_1", "box_4")
_ROLE_AMOUNTS = {
    "india_gst_books": ("tax_amount", "igst", "cgst", "sgst", "igst_amt", "cgst_amt", "sgst_amt"),
    "india_gstr2b": ("tax_amount", "igst", "cgst", "sgst", "igst_amt", "cgst_amt", "sgst_amt"),
    "india_payroll_register": ("gross_pay", "net_pay", "tds", "epf"),
    "india_payroll_challans": ("amount", "paid_amount", "amount_paid"),
    "uk_vat_books": ("vat_amount", "tax_amount"),
    "uk_vat_return": (*_UK_VAT_BOXES, "output_vat", "input_vat"),
    "uk_payroll_register": ("paye_tax", "paye", "employee_nic", "ee_nic", "employer_nic", "er_nic"),
    "uk_rti_remittances": ("remitted_amount", "paid_amount", "amount"),
    "uk_dormant_entities": ("movement_amount", "amount"),
    "uk_revenue": ("taxable_supplies", "net_amount", "amount"),
    "uk_tax_summary": ("taxable_total_profits", "taxable_profits", "taxable_profit", "taxable_income"),
    "uae_vat_books": ("vat_amount", "tax_amount"),
    "uae_vat_return": ("output_vat", "input_vat"),
    "uae_payroll_register": ("net_pay", "net_salary", "amount"),
    "uae_wps_transfers": ("wps_amount", "paid_amount", "amount"),
    "uae_tax_summary": ("taxable_income", "net_profit"),
    "uae_revenue": ("taxable_supplies", "net_amount", "amount"),
}


def _is_tax_register(fields: dict[str, Any]) -> bool:
    """A row of a sales tax register names its side, sale or purchase, its document and its tax."""
    return (
        trade_side(first_supplied(fields, *SIDE_FIELDS)) is not None
        and any(key in fields for key in ("document", "document_no", "document_number", "doc_no", "invoice", "invoice_no", "invoice_number", "invoice_id", "bill_no"))
        and any(_has_money(fields, key) for key in ("tax", "tax_amount", "vat", "vat_amount", "gst", "gst_amount", "igst", "cgst", "sgst"))
    )


def _foreign_evidence_types(jurisdiction: str, fields: dict[str, Any]) -> list[str]:
    """Prefer agent-mapped roles; only infer country roles from distinctive, usable fields."""
    prefix = {"IN": "india", "UK": "uk", "AE": "uae"}[jurisdiction]
    billed, ledger, posted = _generic_discovery_types(fields)
    role = str(fields.get("evidence_role", "")).strip().lower()
    if role in _ROLE_AMOUNTS and not role.startswith(prefix + "_"):
        return []
    currency = str(first_supplied(fields, "currency", "currency_code", "ccy") or "").strip().upper()
    if not currency or currency == _DEFAULT_CURRENCY[jurisdiction]:
        marker = str(fields.get("report_type", "")).strip().casefold().replace(" ", "_")
        status = str(first_supplied(fields, "company_status", "status") or "").strip().casefold()
        distinctive = {
            "india_gst_books": False,
            "india_gstr2b": False,
            "india_payroll_register": False,
            "india_payroll_challans": False,
            "uk_vat_books": billed and "vat_amount" in fields,
            "uk_vat_return": any(key in fields for key in _UK_VAT_BOXES),
            "uk_payroll_register": any(key in fields for key in _ROLE_AMOUNTS["uk_payroll_register"]),
            "uk_rti_remittances": marker == "rti_remittance",
            "uk_dormant_entities": status == "dormant",
            "uk_revenue": "taxable_supplies" in fields,
            "uk_tax_summary": any(key in fields for key in ("taxable_total_profits", "taxable_profits", "associated_companies", "number_of_associated_companies")),
            "uae_vat_books": billed and any(key in fields for key in ("trn", "uae_trn")),
            "uae_vat_return": marker in {"vat_201", "vat201"},
            "uae_payroll_register": marker == "payroll_register",
            "uae_wps_transfers": "wps_amount" in fields or marker == "wps_transfer",
            "uae_tax_summary": any(key in fields for key in ("ct_regime", "ct_provision")),
            "uae_revenue": "taxable_supplies" in fields,
        }
        matched = [
            kind for kind, recognized in distinctive.items()
            if kind.startswith(prefix + "_") and (role == kind if role else recognized)
            and any(_has_money(fields, key) for key in _ROLE_AMOUNTS[kind])
        ]
        if not matched and not role and _is_tax_register(fields):
            matched = [{"IN": "india_gst_books", "UK": "uk_vat_books", "AE": "uae_vat_books"}[jurisdiction]]
        if matched:
            return matched
    return [kind for kind, matched in (
        ("invoices_or_bills", billed), ("general_ledger", ledger), ("bank_activity", posted and not (billed or ledger)),
    ) if matched]


def _discovery_scope(kind: str, fields: dict[str, Any]) -> tuple[str, ...]:
    entity = first_supplied(fields, "legal_entity_id", "legal_entity", "entity_id", "entity", "company_id", "subsidiary", "company_name")
    if kind in {"contractor_payments", "vendor_master_or_w9"}:
        # A vendor master or W-9 identifies the payer's counterparty and normally has no monetary period.
        return (str(entity).strip().casefold() if entity is not None else "",)
    period = first_supplied(fields, *_DISCOVERY_PERIODS.get(kind, _PERIOD))
    currency = first_supplied(fields, "currency", "currency_code", "ccy")
    sales_tax = kind in {"sales_tax_books", "sales_tax_returns"}
    state = first_supplied(fields, *_STATE) if sales_tax else None
    registration = None
    if sales_tax:
        registration = first_supplied(fields, "sales_tax_registration_id", "sales_tax_account_id")
    elif kind in {"uk_vat_books", "uk_vat_return", "uae_vat_books", "uae_vat_return"}:
        registration = first_supplied(fields, "filing_registration_id", "vat_registration_id")
    elif kind in {"india_gst_books", "india_gstr2b"}:
        registration = first_supplied(fields, "filing_registration_id", "registration_id", "recipient_gstin")
    return tuple(str(value).strip().casefold() if value is not None else "" for value in (
        entity, currency, period, state, registration,
    ))


def _discovery_source_file(label: str) -> str:
    # map_table labels workbook citations as file#sheet. All sheets share an original.
    name = re.sub(r"(\.(?:xlsx|xlsm|xlsb|xls|ods))#.*$", r"\1", label, flags=re.IGNORECASE)
    name = posixpath.normpath(name.replace("\\", "/"))
    return name.casefold() if os.name == "nt" or re.match(r"^(?:[A-Za-z]:/|//)", name) else name


def _independent_discovery_sources(left: tuple[str, str], right: tuple[str, str]) -> bool:
    left_input, left_original = left
    right_input, right_original = right
    if left_input == right_input or left_original == right_original:
        return False
    # A bare citation cannot disambiguate an original with the same filename.
    return not (
        left_original == posixpath.basename(right_original)
        or right_original == posixpath.basename(left_original)
    )


def independent_record_sources(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Check that loaded records cite distinguishable originals and physical inputs."""
    def identities(row: dict[str, Any]) -> tuple[str, str]:
        original = str(row.get("_original_source") or row.get("_source_file") or "").strip()
        physical = str(row.get("_input_identity") or "").strip()
        return physical, _discovery_source_file(original) if original else ""

    first, second = identities(left), identities(right)
    return all(first + second) and _independent_discovery_sources(first, second)


def _scoped_pair_status(
    first: dict[tuple[str, ...], set[tuple[str, str]]],
    second: dict[tuple[str, ...], set[tuple[str, str]]],
    *, required_positions: tuple[int, ...] = (),
) -> str:
    if not first or not second:
        return "missing_evidence"
    common_scopes = {
        scope for scope in first.keys() & second.keys() if all(scope[index] for index in required_positions)
    }
    for scope in common_scopes:
        if any(_independent_discovery_sources(left, right) for left in first[scope] for right in second[scope]):
            return "ready"
    return "independent_source_needed" if common_scopes else "scope_needed"


def build_us_discovery_plan(
    records: Iterable[dict[str, Any]] | None, *, focus: str = "general",
) -> dict[str, Any]:
    return build_country_discovery_plan(records, jurisdiction="US", focus=focus)


def build_country_discovery_plan(
    records: Iterable[dict[str, Any]] | None, *, jurisdiction: str, focus: str = "general",
) -> dict[str, Any]:
    """Route recognized evidence to a bounded check and suggest one blocking request."""
    jurisdiction = normalize_jurisdiction(jurisdiction)
    if focus not in DISCOVERY_FOCUSES.get(jurisdiction, ()):
        raise ValueError(f"Unsupported {jurisdiction} discovery focus: {focus}")
    local_routes = _COUNTRY_DISCOVERY_ROUTES[jurisdiction]
    route_specs = {**local_routes, **_UNIVERSAL_DISCOVERY_ROUTES}

    all_kinds = dict.fromkeys(kind for _, kinds, _, _ in route_specs.values() for kind in kinds)
    counts = dict.fromkeys(all_kinds, 0)
    citations: dict[str, dict[tuple[str, str], None]] = {kind: {} for kind in all_kinds}
    inputs: dict[str, set[str]] = {kind: set() for kind in all_kinds}
    paired_kinds = {kind for _, kinds, _, _ in route_specs.values() if len(kinds) == 2 for kind in kinds}
    scoped_inputs: dict[str, dict[tuple[str, ...], set[tuple[str, str]]]] = {
        kind: defaultdict(set) for kind in paired_kinds
    }
    balance_types: dict[tuple[str, ...], set[str]] = defaultdict(set)
    excluded_rows = 0
    for row in records or ():
        if not isinstance(row, dict):
            continue
        fields = _discovery_fields(row)
        country = str(fields.get("entity_country", "")).strip().upper()
        mismatched_country = country and _ALIASES.get(country, _ALIASES.get(country.replace(".", ""))) != jurisdiction
        mismatched_scope = review_jurisdiction_match(fields, jurisdiction, declared=jurisdiction) != "included"
        if mismatched_country or mismatched_scope:
            excluded_rows += 1
            continue
        if fields.get("evidence_role") == "balance_sheet":
            kind = str(fields.get("account_type", "")).strip().casefold()
            kinds = []
            if kind in {"asset", "liability", "equity"} and any(
                _has_money(fields, key) for key in ("amount", "balance", "debit", "credit")
            ):
                kinds = ["balance_sheet"]
                balance_types[_discovery_scope("balance_sheet", fields)].add(kind)
        else:
            kinds = _us_evidence_types(fields) if jurisdiction == "US" else _foreign_evidence_types(jurisdiction, fields)
        if not kinds:
            continue
        label = str(first_supplied(row, "_source_file", "source_file", "_mapped_file", "mapped_file", "file",
                                   "_input_file", "input_file", "input_filename") or "provided-records").strip()
        origin = str(first_supplied(row, "_input_identity") or label).strip()
        original = _discovery_source_file(str(first_supplied(row, "_original_source") or label).strip())
        locator = first_supplied(row, "_source_row", "source_row")
        for kind in kinds:
            counts[kind] += 1
            if len(citations[kind]) < 5:
                citations[kind][(label, str(locator) if locator is not None else "?")] = None
            inputs[kind].add(origin)
            if kind in scoped_inputs:
                scoped_inputs[kind][_discovery_scope(kind, fields)].add((origin, original))

    evidence = {
        kind: {
            "row_count": counts[kind],
            "sources": [{"file": file, "row": row} for file, row in citations[kind]],
            "inputs": sorted(inputs[kind]),
        }
        for kind in all_kinds
    }
    recommendations: dict[str, dict[str, Any]] = {}
    for priority, (name, (check, required_kinds, routes, why)) in enumerate(route_specs.items(), 1):
        required_positions = () if jurisdiction == "US" else (0, 1, 2, 4) if name in {"vat", "gst"} else (0, 1, 2)
        status = (
            _scoped_pair_status(*(scoped_inputs[kind] for kind in required_kinds), required_positions=required_positions)
            if len(required_kinds) == 2
            else "ready" if counts[required_kinds[0]] else "missing_evidence"
        )
        if name == "balance-sheet" and not any(
            all(scope[:3]) and types == {"asset", "liability", "equity"}
            for scope, types in balance_types.items()
        ):
            status = "missing_evidence"
        recommendations[name] = {
            "focus": name, "priority": priority, "check": check, "evidence_needed": list(required_kinds), "why": why,
            "routes": [{"command": command, "input_flags": list(flags)} for command, flags in routes],
            "status": "ready" if status == "ready" else "needs_evidence",
            "blocker": None if status == "ready" else status,
        }

    ready = [item["focus"] for item in recommendations.values() if item["status"] == "ready"]
    eligible = ready if focus == "general" else [name for name in ready if name == focus]
    next_check = eligible[0] if eligible else None
    follow_up_order = ("payroll", "contractors", "sales-tax", "form-941-returns") if jurisdiction == "US" else local_routes
    follow_up = focus if focus != "general" else next(
        (name for name in follow_up_order
         if any(counts[kind] for kind in recommendations[name]["evidence_needed"])),
        "general",
    )
    missing = [item for item in recommendations.values() if item["status"] == "needs_evidence"]
    coverage = ["Confirm source identity, scope and field mapping before running a check. Discovery inventories evidence shapes."]
    if excluded_rows:
        coverage.append(f"Skipped {excluded_rows} row(s) explicitly assigned to a different jurisdiction.")
    coverage.extend(f"{item['check']}: {item['blocker'].replace('_', ' ')}." for item in missing)
    return {
        "jurisdiction": jurisdiction,
        "mode": "discovery_only",
        "size_independent": True,
        "size_questions_skipped": True,
        "review_status": _JURISDICTION_CHECKS[jurisdiction]["review_status"],
        "focus": focus,
        "input_summary": counts,
        "evidence_inventory": evidence,
        "recommended_next_checks": list(recommendations.values()),
        "next_check": recommendations.get(next_check) if next_check else None,
        "critical_question": None if next_check else _discovery_request(jurisdiction, follow_up, recommendations, counts),
        "coverage_limitations": coverage,
    }


_COUNTRY_DISCOVERY_RECORDS = {
    "india_gst_books": "the purchase register mapped to the company's GST registration",
    "india_gstr2b": "the GSTR-2B download for that registration and return period",
    "india_payroll_register": "the approved payroll register",
    "india_payroll_challans": "the posted statutory remittance challans",
    "uk_vat_books": "the VAT invoice register",
    "uk_vat_return": "the filed VAT return with Boxes 1, 4, 6 and 7",
    "uk_payroll_register": "the payroll register showing PAYE and NIC",
    "uk_rti_remittances": "the HMRC remittance record for the tax month",
    "uk_dormant_entities": "the company's dormancy declaration and activity schedule",
    "uk_revenue": "sales by month for at least the last 12 months, with the VAT treatment of each line,",
    "uk_tax_summary": "the Corporation Tax computation with taxable profits, period dates and associated companies",
    "uae_vat_books": "the VAT invoice register",
    "uae_vat_return": "the filed VAT 201 showing output and recoverable input VAT",
    "uae_payroll_register": "the approved net payroll register",
    "uae_wps_transfers": "the posted WPS transfer or bank confirmation",
    "uae_tax_summary": "the entity's corporate-tax computation and regime confirmation",
    "uae_revenue": "supplies by month for at least the last 12 months, with the VAT treatment of each line,",
    "us_tax_summary": "the federal tax summary with taxable income, tax year dates and tax classification",
    "mileage_log": "the mileage log with trip dates, miles and business purpose",
    "bank_activity": "a posted bank or card activity export",
    "invoices_or_bills": "an invoice or bill register",
    "general_ledger": "a general ledger or trial balance",
    "balance_sheet": "the balance sheet with assets, liabilities and equity",
}


def _discovery_request(
    jurisdiction: str, focus: str, recommendations: dict[str, dict[str, Any]], counts: dict[str, int],
) -> str:
    if jurisdiction == "US":
        return _us_discovery_request(focus, recommendations, counts)
    if focus == "general":
        country = _JURISDICTION_CHECKS[jurisdiction]["name"]
        return f"Please provide one authorized business export for the entity in {country} (bank/card activity, invoices/bills, or general ledger)."
    check = recommendations[focus]
    kinds = check["evidence_needed"]
    if check["blocker"] == "scope_needed":
        scope = "legal entity, currency, tax registration and filing period" if focus in {"vat", "gst"} else "employer, currency and payroll period"
        return f"Which {scope} are covered by both records?"
    if check["blocker"] == "independent_source_needed":
        return f"Please obtain {_COUNTRY_DISCOVERY_RECORDS[kinds[-1]]} independently of the other record."
    kind = next((kind for kind in kinds if not counts[kind]), kinds[0])
    return f"Please provide {_COUNTRY_DISCOVERY_RECORDS[kind]} for the entity and period under review."


def _us_discovery_request(
    focus: str, recommendations: dict[str, dict[str, Any]], counts: dict[str, int],
) -> str:
    if focus == "general":
        return "Please provide one authorized US business export (bank/card activity, invoices/bills, or general ledger)."
    exports = {
        "bank": "a posted bank or card activity export",
        "invoices": "an invoice or bill register",
        "ledger": "a general ledger or trial balance",
        "balance-sheet": _COUNTRY_DISCOVERY_RECORDS["balance_sheet"],
        "corporate-tax": _COUNTRY_DISCOVERY_RECORDS["us_tax_summary"],
        "mileage": _COUNTRY_DISCOVERY_RECORDS["mileage_log"],
    }
    if focus in exports:
        return f"Please provide {exports[focus]} for the account, entity and period under review."

    check = recommendations[focus]
    if check["blocker"] == "scope_needed":
        return {
            "contractors": "Which paying entity and tax year do the contractor payments cover, and which vendor/W-9 export belongs to that entity?",
            "sales-tax": "Which legal entity, state registration and filing period are covered by both the sales-tax books and the return?",
            "payroll": "Which employer and liability period are covered by both the payroll register and the tax deposits?",
            "form-941-returns": "Which employer and quarter are covered by both the payroll register and the Form 941 return?",
        }[focus]
    if check["blocker"] == "independent_source_needed":
        return {
            "contractors": "Please provide an independent contractor payment or vendor/W-9 export/source so the supplied vendor and payment records can be compared.",
            "sales-tax": "Please provide an independent state sales-tax books or returns export/source so the supplied records can be tied out.",
            "payroll": "Please provide an independent payroll-tax deposit export/source (clearly identified Form 941 or EFTPS, including deposit dates) to tie out the payroll register.",
            "form-941-returns": "Please provide the filed Form 941 return from a source other than the payroll register, so the two can be tied out.",
        }[focus]
    first, second = check["evidence_needed"]
    if counts[first]:
        return {
            "contractors": "Please provide an independent vendor master or W-9 export/source to compare with contractor payments.",
            "sales-tax": "Please provide the missing state sales-tax return to tie out the sales-tax books.",
            "payroll": "Please provide the missing payroll-tax deposit record (clearly identified Form 941 or EFTPS, including deposit dates) to tie out the payroll register.",
            "form-941-returns": "Please provide the filed Form 941 returns, with total tax after adjustments and filing dates, to tie out the payroll register.",
        }[focus]
    requests = {
        "contractors": "Please provide the missing contractor payment export to compare with the vendor/W-9 record.",
        "sales-tax": "Please provide an independent state sales-tax books export/source to tie out the sales-tax return.",
        "payroll": "Please provide an independent payroll register export/source to tie out the Form 941/EFTPS deposit record.",
        "form-941-returns": "Please provide an independent payroll register export/source to tie out the Form 941 return.",
    }
    first_exports = {
        "contractors": "the contractor payment export for the tax year under review",
        "sales-tax": "the sales-tax books for the state registration and filing period under review",
        "payroll": "the payroll register for the employer and period under review",
        "form-941-returns": "the payroll register for the employer and quarter under review",
    }
    return requests[focus] if counts[second] else f"Please provide {first_exports[focus]}."
