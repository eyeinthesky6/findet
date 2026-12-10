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


_US_DISCOVERY_ROUTES = {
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
}
US_DISCOVERY_FOCUSES = ("general", *_US_DISCOVERY_ROUTES)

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
    "payroll_register": (*_PERIOD, "pay_period"),
    "form_941_deposits": (*_PERIOD, "liability_period", "pay_period"),
}


def _discovery_fields(row: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, value in row.items():
        if value is not None and (not isinstance(value, str) or value.strip()):
            header = re.sub(r"[^a-z0-9]+", "_", str(key).lower()).strip("_")
            fields.setdefault(header, value)
    return fields


def _us_evidence_types(fields: dict[str, Any]) -> list[str]:
    def has(*aliases: str) -> bool:
        return any(alias in fields for alias in aliases)

    def has_money(*aliases: str) -> bool:
        value = first_supplied(fields, *aliases)
        if value is None:
            return False
        try:
            parse_decimal(value)
        except (FinDataError, TypeError):
            return False
        return True

    has_party = has(*_PARTY)
    vendor = has_party and has("ein", "us_ein", "w9_on_file", "entity_type", "tax_classification", "tin", "w_9", "w9")
    billed = has(
        "invoice", "invoice_id", "invoice_no", "invoice_number", "bill", "bill_id", "bill_number",
        "bill_no", "bill_num", "bill_reference", "bill_ref", "receipt_number",
    ) and has_money(*_AMOUNT)
    ledger = has("account", "account_name", "account_code", "gl_account", "gl_code", "ledger") and (
        has_money("debit", "debit_amount") or has_money("credit", "credit_amount")
        or has_money("balance", "ending_balance", "closing_balance")
    )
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
    # Give a recognized specific report precedence over generic transaction columns.
    bank = (
        not (billed or ledger or payroll or deposit or returns or books)
        and has(*_POSTING_DATE) and (has_money(*_AMOUNT) or has_money(*_DEBIT) or has_money(*_CREDIT))
        and has("description", "memo", "merchant", "payee", "counterparty", "transaction_type", "bank_account_id")
    )
    payment_party = has(*_PAYMENT_PARTY) or (
        has_party and has("paid_amount", "contractor_payment_amount", "payment_id", "payment_date", "pay_date")
    )
    payment = payment_party and has_money(*_AMOUNT) and not (bank or billed or ledger or payroll or deposit or returns or books)
    payment = payment or (
        bank and has("vendor_id", *_CONTRACTOR_PARTY) and has_money("paid_amount", "contractor_payment_amount")
    )
    return [kind for kind, recognized in (
        ("vendor_master_or_w9", vendor), ("contractor_payments", payment),
        ("sales_tax_books", books), ("sales_tax_returns", returns),
        ("payroll_register", payroll), ("form_941_deposits", deposit),
        ("bank_activity", bank), ("invoices_or_bills", billed), ("general_ledger", ledger),
    ) if recognized]


def _discovery_scope(kind: str, fields: dict[str, Any]) -> tuple[str, ...]:
    entity = first_supplied(fields, "legal_entity_id", "legal_entity", "entity_id", "entity", "company_id", "subsidiary")
    if kind in {"contractor_payments", "vendor_master_or_w9"}:
        # A vendor master or W-9 identifies the payer's counterparty and normally has no monetary period.
        return (str(entity).strip().casefold() if entity is not None else "",)
    period = first_supplied(fields, *_DISCOVERY_PERIODS.get(kind, _PERIOD))
    currency = first_supplied(fields, "currency", "currency_code", "ccy")
    sales_tax = kind in {"sales_tax_books", "sales_tax_returns"}
    state = first_supplied(fields, *_STATE) if sales_tax else None
    registration = first_supplied(fields, "sales_tax_registration_id", "sales_tax_account_id") if sales_tax else None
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


def _scoped_pair_status(
    first: dict[tuple[str, ...], set[tuple[str, str]]],
    second: dict[tuple[str, ...], set[tuple[str, str]]],
) -> str:
    if not first or not second:
        return "missing_evidence"
    common_scopes = first.keys() & second.keys()
    for scope in common_scopes:
        if any(_independent_discovery_sources(left, right) for left in first[scope] for right in second[scope]):
            return "ready"
    return "independent_source_needed" if common_scopes else "scope_needed"


def build_us_discovery_plan(
    records: Iterable[dict[str, Any]] | None, *, focus: str = "general",
) -> dict[str, Any]:
    """Route recognized evidence to a bounded check and suggest one blocking request."""
    if focus not in US_DISCOVERY_FOCUSES:
        raise ValueError(f"Unsupported US discovery focus: {focus}")

    all_kinds = dict.fromkeys(kind for _, kinds, _, _ in _US_DISCOVERY_ROUTES.values() for kind in kinds)
    counts = dict.fromkeys(all_kinds, 0)
    citations: dict[str, dict[tuple[str, str], None]] = {kind: {} for kind in all_kinds}
    inputs: dict[str, set[str]] = {kind: set() for kind in all_kinds}
    paired_kinds = {kind for _, kinds, _, _ in _US_DISCOVERY_ROUTES.values() if len(kinds) == 2 for kind in kinds}
    scoped_inputs: dict[str, dict[tuple[str, ...], set[tuple[str, str]]]] = {
        kind: defaultdict(set) for kind in paired_kinds
    }
    excluded_rows = 0
    for row in records or ():
        if not isinstance(row, dict):
            continue
        fields = _discovery_fields(row)
        jurisdiction = first_supplied(fields, "entity_jurisdiction", "jurisdiction", "tax_jurisdiction")
        country = str(fields.get("entity_country", "")).strip().upper().replace(".", "")
        if (country and _ALIASES.get(country) != "US") or _ALIASES.get(str(jurisdiction).strip().upper(), "US") != "US":
            excluded_rows += 1
            continue
        kinds = _us_evidence_types(fields)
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
    for priority, (name, (check, required_kinds, routes, why)) in enumerate(_US_DISCOVERY_ROUTES.items(), 1):
        status = (
            _scoped_pair_status(*(scoped_inputs[kind] for kind in required_kinds)) if len(required_kinds) == 2
            else "ready" if counts[required_kinds[0]] else "missing_evidence"
        )
        recommendations[name] = {
            "focus": name, "priority": priority, "check": check, "evidence_needed": list(required_kinds), "why": why,
            "routes": [{"command": command, "input_flags": list(flags)} for command, flags in routes],
            "status": "ready" if status == "ready" else "needs_evidence",
            "blocker": None if status == "ready" else status,
        }

    ready = [item["focus"] for item in recommendations.values() if item["status"] == "ready"]
    eligible = ready if focus == "general" else [name for name in ready if name == focus]
    next_check = eligible[0] if eligible else None
    follow_up = focus if focus != "general" else next(
        (name for name in ("payroll", "contractors", "sales-tax")
         if any(counts[kind] for kind in recommendations[name]["evidence_needed"])),
        "general",
    )
    missing = [item for item in recommendations.values() if item["status"] == "needs_evidence"]
    coverage = ["Confirm source identity, scope and field mapping before running a check. Discovery inventories evidence shapes."]
    if excluded_rows:
        coverage.append(f"Skipped {excluded_rows} row(s) explicitly assigned to a different jurisdiction.")
    coverage.extend(f"{item['check']}: {item['blocker'].replace('_', ' ')}." for item in missing)
    return {
        "jurisdiction": "US",
        "mode": "discovery_only",
        "size_independent": True,
        "size_questions_skipped": True,
        "review_status": _JURISDICTION_CHECKS["US"]["review_status"],
        "focus": focus,
        "input_summary": counts,
        "evidence_inventory": evidence,
        "recommended_next_checks": list(recommendations.values()),
        "next_check": recommendations.get(next_check) if next_check else None,
        "critical_question": None if next_check else _us_discovery_request(follow_up, recommendations, counts),
        "coverage_limitations": coverage,
    }


def _us_discovery_request(
    focus: str, recommendations: dict[str, dict[str, Any]], counts: dict[str, int],
) -> str:
    if focus == "general":
        return "Please provide one authorized US business export (bank/card activity, invoices/bills, or general ledger)."
    exports = {
        "bank": "a posted bank or card activity export",
        "invoices": "an invoice or bill register",
        "ledger": "a general ledger or trial balance",
    }
    if focus in exports:
        return f"Please provide {exports[focus]} for the account, entity and period under review."

    check = recommendations[focus]
    if check["blocker"] == "scope_needed":
        return {
            "contractors": "Which paying entity and tax year do the contractor payments cover, and which vendor/W-9 export belongs to that entity?",
            "sales-tax": "Which legal entity, state registration and filing period are covered by both the sales-tax books and the return?",
            "payroll": "Which employer and liability period are covered by both the payroll register and the tax deposits?",
        }[focus]
    if check["blocker"] == "independent_source_needed":
        return {
            "contractors": "Please provide an independent contractor payment or vendor/W-9 export/source so the supplied vendor and payment records can be compared.",
            "sales-tax": "Please provide an independent state sales-tax books or returns export/source so the supplied records can be tied out.",
            "payroll": "Please provide an independent payroll-tax deposit export/source (clearly identified Form 941 or EFTPS, including deposit dates) to tie out the payroll register.",
        }[focus]
    first, second = check["evidence_needed"]
    if counts[first]:
        return {
            "contractors": "Please provide an independent vendor master or W-9 export/source to compare with contractor payments.",
            "sales-tax": "Please provide the missing state sales-tax return to tie out the sales-tax books.",
            "payroll": "Please provide the missing payroll-tax deposit record (clearly identified Form 941 or EFTPS, including deposit dates) to tie out the payroll register.",
        }[focus]
    requests = {
        "contractors": "Please provide the missing contractor payment export to compare with the vendor/W-9 record.",
        "sales-tax": "Please provide an independent state sales-tax books export/source to tie out the sales-tax return.",
        "payroll": "Please provide an independent payroll register export/source to tie out the Form 941/EFTPS deposit record.",
    }
    first_exports = {
        "contractors": "the contractor payment export for the tax year under review",
        "sales-tax": "the sales-tax books for the state registration and filing period under review",
        "payroll": "the payroll register for the employer and period under review",
    }
    return requests[focus] if counts[second] else f"Please provide {first_exports[focus]}."
