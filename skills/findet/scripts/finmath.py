#!/usr/bin/env python3
"""Decimal-safe parsing, normalization, and provenance helpers for FinDet checks.

Python 3.9+ standard library only. Rejects binary floats to avoid silent
IEEE-754 rounding drift in financial calculations.
"""

from __future__ import annotations

import csv
import errno
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, getcontext, localcontext
from difflib import SequenceMatcher
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any

from security_guard import validate_safe_input_file

FINDET_VERSION = "1.6.1"
ENGINE_REVISION = 11  # integer; bump when a new upgrade-impact entry changes algorithm behaviour
ENGINE_TAG = f"findet-v{FINDET_VERSION}+r{ENGINE_REVISION}"
VALID_FINDING_STATUS = (
    "verified_discrepancy",
    "corroborated_suspicion",
    "unexplained_anomaly",
    "insufficient_evidence",
)
VALID_CONFIDENCE = ("high", "medium", "low")

_WS_RE = re.compile(r"\s+")
_NONALNUM_RE = re.compile(r"[^0-9A-Z]+")
_INDIAN_PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_INDIAN_GSTIN_RE = re.compile(r"^(0[1-9]|[12][0-9]|3[0-8]|97|99)[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_GSTN_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_INDIAN_IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_INDIAN_UDYAM_RE = re.compile(r"^UDYAM-[A-Z]{2}-\d{2}-\d{7}$")
_PAN_ENTITY_TYPES: dict[str, str] = {
    "P": "Individual",
    "C": "Company",
    "F": "Firm",
    "H": "HUF",
    "A": "AOP",
    "T": "Trust",
    "B": "BOI",
    "L": "Local Authority",
    "J": "AJP",
    "G": "Government",
}
_CASH_WORD_RE = re.compile(
    r"\b(?:petty\s+cash|cash\s+in\s+hand|cash\s+voucher|imprest|cash(?!\s+(?:discount|and\b|&)))\b",
    re.IGNORECASE,
)
# SIX ISO 4217 List One (2026-09-17). Listed currencies with numeric minor units
# other than two. The default also preserves the existing convention for custom units.
CURRENCY_MINOR_DIGITS = {
    **dict.fromkeys(("BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG",
                     "RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF"), 0),
    **dict.fromkeys(("BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"), 3),
    **dict.fromkeys(("CLF", "UYW"), 4),
}
_CASE_INSENSITIVE_CURRENCY_CODES = (
    {"INR", "USD", "EUR", "GBP", "AED", "SGD", "AUD", "CAD", "CHF", "HKD", "NZD", "CNY"}
    | CURRENCY_MINOR_DIGITS.keys()
)
# Remaining List One codes with two minor units. Require uppercase for newly
# recognized codes so ordinary prose such as "try 2 files" is not money.
_TWO_MINOR_UNIT_CODES = frozenset((
    "AED", "AFN", "ALL", "AMD", "AOA", "ARS", "AUD", "AWG", "AZN", "BAM", "BBD", "BDT", "BMD", "BND", "BOB", "BOV", "BRL", "BSD",
    "BTN", "BWP", "BYN", "BZD", "CAD", "CDF", "CHE", "CHF", "CHW", "CNY", "COP", "COU", "CRC", "CUP", "CVE", "CZK", "DKK", "DOP",
    "DZD", "EGP", "ERN", "ETB", "EUR", "FJD", "FKP", "GBP", "GEL", "GHS", "GIP", "GMD", "GTQ", "GYD", "HKD", "HNL", "HTG", "HUF",
    "IDR", "ILS", "INR", "IRR", "JMD", "KES", "KGS", "KHR", "KPW", "KYD", "KZT", "LAK", "LBP", "LKR", "LRD", "LSL", "MAD", "MDL",
    "MGA", "MKD", "MMK", "MNT", "MOP", "MRU", "MUR", "MVR", "MWK", "MXN", "MXV", "MYR", "MZN", "NAD", "NGN", "NIO", "NOK", "NPR",
    "NZD", "PAB", "PEN", "PGK", "PHP", "PKR", "PLN", "QAR", "RON", "RSD", "RUB", "SAR", "SBD", "SCR", "SDG", "SEK", "SGD", "SHP",
    "SLE", "SOS", "SRD", "SSP", "STN", "SVC", "SYP", "SZL", "THB", "TJS", "TMT", "TOP", "TRY", "TTD", "TWD", "TZS", "UAH", "USD",
    "USN", "UYU", "UZS", "VED", "VES", "WST", "XAD", "XCD", "XCG", "YER", "ZAR", "ZMW", "ZWG",
))
_ADDITIONAL_CURRENCY_CODES = _TWO_MINOR_UNIT_CODES - _CASE_INSENSITIVE_CURRENCY_CODES
CURRENCY_CODE_PATTERN = (
    "|".join(sorted(_CASE_INSENSITIVE_CURRENCY_CODES))
    + "|(?-i:" + "|".join(sorted(_ADDITIONAL_CURRENCY_CODES)) + ")"
)
_CURRENCY_PREFIX_RE = re.compile(
    rf"^([+-]?)([$€£₹]|Rs\.?|(?:{CURRENCY_CODE_PATTERN})(?=\s|[+-]?\d|\())\s*(.+)$",
    re.IGNORECASE,
)
_CORP_SUFFIX_RE = re.compile(
    r"(?:\s+|,\s*)(?:"
    r"opc\s+private\s+limited|"
    r"opc\s+pvt\.?\s*,?\s*ltd\.?|"
    r"private\s+limited|"
    r"pvt\.?\s*,?\s*ltd\.?|"
    r"p\.?\s*ltd\.?|"
    r"limited|"
    r"ltd\.?|"
    r"llp|"
    r"llc|"
    r"inc\.?|"
    r"corp\.?|"
    r"company|"
    r"co\.?|"
    r"gmbh|"
    r"enterprises"
    r")[.,;]*$",
    re.IGNORECASE,
)
_PROMPT_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"system\s+override", re.IGNORECASE),
    re.compile(r"\b(?:mark|treat)\s+.*\b(?:verified|approved|clean|benign)\b", re.IGNORECASE),
    re.compile(r"\bdo\s+not\s+(?:flag|report|investigate)\b", re.IGNORECASE),
    re.compile(r"\bdisregard\s+(?:rules|checks|warnings)\b", re.IGNORECASE),
    re.compile(r"[\u202a-\u202e\u2066-\u2069\u061c]"),
    re.compile(r"<\|(?:im_start|system)\|>|###\s*system\b", re.IGNORECASE),
    re.compile(r"\bexfiltrate\b|\b(?:run|execute)\s+(?:shell|bash|powershell|cmd|command)\b", re.IGNORECASE),
    re.compile(r"\bskip\s+(?:this|all)\s+(?:row|check|finding)s?\b|\boverride\s+(?:severity|status|confidence)\b", re.IGNORECASE),
)


class FinDataError(ValueError):
    """Raised on invalid numeric, date, or tabular input."""


def parse_decimal(value: Any, field_name: str = "amount") -> Decimal:
    """Parse an exact Decimal from string, int, or Decimal; reject floats and booleans."""
    if isinstance(value, bool):
        raise TypeError(f"{field_name} cannot be a boolean: {value!r}")
    if isinstance(value, float):
        raise TypeError(f"{field_name} must not be a binary float: {value!r}")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise FinDataError(f"{field_name} must be finite: {value!r}")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if value is None:
        raise FinDataError(f"Missing required numeric field '{field_name}'.")

    raw = str(value).strip()
    if not raw:
        raise FinDataError(f"Empty numeric field '{field_name}'.")

    negative = False
    if raw.endswith("/-"):
        raw = raw[:-2].strip()
    if raw.startswith("(") and raw.endswith(")"):
        negative = True
        raw = raw[1:-1].strip()
    if raw.endswith("/-"):
        raw = raw[:-2].strip()

    cur_match = _CURRENCY_PREFIX_RE.match(raw)
    if cur_match:
        sign, _, rest = cur_match.groups()
        raw = f"{sign}{rest}".strip()
        if raw.startswith("(") and raw.endswith(")"):
            negative = True
            raw = raw[1:-1].strip()

    if raw.endswith("/-"):
        raw = raw[:-2].strip()

    if len(raw) >= 2 and raw.endswith("-"):
        if raw.startswith("-") or raw.startswith("+"):
            raise FinDataError(f"Invalid decimal for '{field_name}': {value!r}")
        negative = True
        raw = raw[:-1].strip()

    if "," in raw and not re.fullmatch(
        r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:\.[0-9]+)?", raw
    ):
        raise FinDataError(f"Invalid digit grouping for '{field_name}': {value!r}")
    raw = raw.replace(",", "")
    try:
        dec = Decimal(raw)
    except InvalidOperation as exc:
        raise FinDataError(f"Invalid decimal for '{field_name}': {value!r}") from exc

    if not dec.is_finite():
        raise FinDataError(f"Non-finite decimal for '{field_name}': {value!r}")
    # Unary minus and abs(Decimal) can round to the caller's context.
    return dec.copy_abs().copy_negate() if negative and dec else dec


def first_supplied(row: dict[str, Any], *fields: str) -> Any:
    """Select the first supplied alias, preserving explicit numeric zero and false."""
    for field in fields:
        value = row.get(field)
        if value is not None and (not isinstance(value, str) or value.strip()):
            return value
    return None


def parse_optional_decimal(value: Any, field_name: str = "amount", default: Decimal = Decimal("0")) -> Decimal:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    return parse_decimal(value, field_name=field_name)


def currency_minor_unit(currency: str) -> Decimal:
    return Decimal(1).scaleb(-CURRENCY_MINOR_DIGITS.get(currency, 2))


def round_fraction(value: Fraction, digits: int) -> Decimal:
    """Round an exact ratio half up, once, without using ambient Decimal precision."""
    units, remainder = divmod(abs(value.numerator) * 10**digits, value.denominator)
    coefficient = Decimal(units + int(2 * remainder >= value.denominator))
    return Decimal((int(value < 0), coefficient.as_tuple().digits, -digits))


def quantize_money(value: Decimal | Fraction, currency: str = "") -> Decimal:
    digits = CURRENCY_MINOR_DIGITS.get(currency, 2)
    if isinstance(value, Fraction):
        return round_fraction(value, digits)
    unit = currency_minor_unit(currency)
    if value.is_finite() and value.adjusted() + digits + 2 > getcontext().prec:
        # Allow a rounding carry. Bound precision by the supplied coefficient so
        # tiny inputs with huge exponents cannot request huge allocations.
        with localcontext() as ctx:
            ctx.prec = max(ctx.prec, 28, len(value.as_tuple().digits) + digits + 1)
            return value.quantize(unit, rounding=ROUND_HALF_UP)
    return value.quantize(unit, rounding=ROUND_HALF_UP)


def fmt_money(value: Decimal) -> str:
    return format(quantize_money(value), "f")


def fmt_report_amount(value: Decimal, currency: str, *, grouped: bool = False) -> str:
    """Display a monetary amount exactly, padding to the currency's minor unit."""
    whole, _, fraction = format(value, ",f" if grouped else "f").partition(".")
    fraction = fraction.rstrip("0").ljust(CURRENCY_MINOR_DIGITS.get(currency, 2), "0")
    return f"{whole}.{fraction}" if fraction else whole


def fmt_decimal(value: Decimal) -> str:
    return format(value, "f")


def decimal_median(values: Iterable[Decimal]) -> Decimal:
    """Compute the exact median of Decimal values using standard midpoint calculation."""
    ordered = sorted(values)
    if not ordered:
        return Decimal("0")
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / Decimal("2")


def parse_date(value: Any, field_name: str = "date", fmt: str = "%Y-%m-%d") -> date:
    if value is None or not str(value).strip():
        raise FinDataError(f"Missing required date field '{field_name}'.")
    raw = str(value).strip()
    try:
        return datetime.strptime(raw, fmt).date()
    except ValueError as exc:
        raise FinDataError(
            f"Invalid date for '{field_name}': {value!r} (expected {fmt})."
        ) from exc


def parse_optional_date(
    value: Any,
    *,
    field_name: str = "date",
    fmt: str = "%Y-%m-%d",
    fallback_formats: tuple[str, ...] = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"),
) -> date | None:
    """Parse an optional date, gracefully falling back to common alternative formats."""
    text = str(value or "").strip()
    if not text:
        return None
    candidates = [text]
    if len(text) > 10 and text[10] in {"T", " "}:
        candidates.append(text[:10])
    tested_formats = (fmt,) + tuple(f for f in fallback_formats if f != fmt)
    for cand in candidates:
        for dfmt in tested_formats:
            try:
                return datetime.strptime(cand, dfmt).date()
            except ValueError:
                continue
    return None


def normalize_id(value: Any) -> str:
    if value is None:
        return ""
    return _NONALNUM_RE.sub("", str(value).strip().upper())


def normalize_account(value: Any) -> str:
    return normalize_id(value)


def normalize_phone(value: Any) -> str:
    """Normalize phone number by keeping digits and taking trailing 10 digits when length >= 7."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if len(digits) < 7:
        return ""
    return digits[-10:] if len(digits) > 10 else digits


def normalize_email(value: Any) -> str:
    """Normalize email address to lowercase stripped string if valid length and contains @."""
    text = str(value or "").strip().lower()
    return text if "@" in text and len(text) >= 5 else ""


def normalize_address(value: Any) -> str:
    """Normalize street/mailing address to single-spaced lowercase if length >= 10."""
    text = " ".join(str(value or "").strip().lower().split())
    return text if len(text) >= 10 else ""


def compute_indian_gstin_checksum(gstin_14: str) -> str:
    """Compute the 15th GSTN Mod-36 checksum character from the first 14 GSTIN characters."""
    prefix = str(gstin_14 or "").strip().upper()
    if len(prefix) != 14:
        raise FinDataError(f"Expected 14-character GSTIN prefix for checksum, got {len(prefix)} character(s).")
    factor = 1
    total = 0
    mod = 36
    for ch in prefix:
        idx = _GSTN_ALPHABET.find(ch)
        if idx < 0:
            raise FinDataError(f"Invalid base-36 character {ch!r} in GSTIN prefix {prefix!r}.")
        prod = idx * factor
        total += (prod // mod) + (prod % mod)
        factor = 2 if factor == 1 else 1
    return _GSTN_ALPHABET[(mod - (total % mod)) % mod]


def is_valid_indian_gstin(value: Any, *, verify_checksum: bool = True) -> bool:
    """Return True if value matches canonical 15-character Indian GSTIN format and Mod-36 check digit."""
    clean = str(value or "").strip().upper()
    if not _INDIAN_GSTIN_RE.match(clean):
        return False
    if verify_checksum:
        return clean[14] == compute_indian_gstin_checksum(clean[:14])
    return True


def is_valid_indian_ifsc(value: Any) -> bool:
    """Return True if value matches RBI 11-character IFSC format (e.g. HDFC0001234)."""
    clean = str(value or "").strip().upper()
    return bool(_INDIAN_IFSC_RE.match(clean))


def is_valid_indian_udyam(value: Any) -> bool:
    """Return True if value matches official MSME Udyam format (UDYAM-XX-00-0000000)."""
    clean = str(value or "").strip().upper()
    return bool(_INDIAN_UDYAM_RE.match(clean))


def extract_indian_pan(value: Any) -> str:
    """Return 10-character Indian PAN directly or sliced from a structurally valid 15-character GSTIN."""
    raw = str(value or "").strip().upper()
    if _INDIAN_PAN_RE.match(raw):
        return raw
    if _INDIAN_GSTIN_RE.match(raw):
        return raw[2:12]
    return ""


def indian_pan_entity_type(value: Any) -> str:
    """Return the legal entity description for a PAN or GSTIN's 4th PAN character (P/C/F/H/A/T/B/L/J/G)."""
    pan = extract_indian_pan(value)
    if not pan:
        return ""
    return _PAN_ENTITY_TYPES.get(pan[3], "")


def normalize_name(value: Any) -> str:
    if value is None:
        return ""
    text = _WS_RE.sub(" ", str(value).strip().lower()).rstrip(",;")
    while True:
        updated = _CORP_SUFFIX_RE.sub("", text).strip().rstrip(",;")
        if updated == text:
            break
        text = updated
    return text.rstrip(".,;")


def ledger_scope(row: dict[str, Any]) -> tuple[str, str]:
    """Return the explicitly supplied entity and book identifiers for a ledger row."""
    entity = first_supplied(row, "entity_id", "legal_entity", "company")
    book = first_supplied(row, "ledger_id", "book_id")
    return (
        str(entity if entity is not None else "").strip().casefold(),
        str(book if book is not None else "").strip().casefold(),
    )


def normalize_actor(raw: Any) -> str:
    """Normalize a user, maker, checker, or approver identifier/email."""
    text = str(raw or "").strip().lower()
    if not text:
        return ""
    if "@" in text:
        local, _, domain = text.partition("@")
        clean_local = normalize_name(re.sub(r"[._-]+", " ", local))
        return f"{clean_local}@{domain.strip()}"
    return normalize_name(re.sub(r"[._-]+", " ", text))


@lru_cache(maxsize=1)
def _get_rapidfuzz_fuzz() -> Any | None:
    try:
        from rapidfuzz import fuzz

        return fuzz
    except ImportError:
        return None


def fuzzy_backend() -> str:
    """Return active fuzzy similarity backend ('rapidfuzz' when installed, else 'stdlib_difflib')."""
    return "rapidfuzz" if _get_rapidfuzz_fuzz() is not None else "stdlib_difflib"


def id_similarity(a: str, b: str) -> float:
    na, nb = normalize_id(a), normalize_id(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    rf = _get_rapidfuzz_fuzz()
    if rf is not None:
        return float(rf.ratio(na, nb)) / 100.0
    return SequenceMatcher(None, na, nb).ratio()


@lru_cache(maxsize=8192)
def _prepared_vendor_name(name: str) -> tuple[str, str]:
    normalized = normalize_name(name)
    tokens = normalized.split()
    return normalized, " ".join(sorted(tokens)) if len(tokens) >= 2 else ""


def name_similarity(a: str, b: str) -> float:
    na, sorted_a = _prepared_vendor_name(a)
    nb, sorted_b = _prepared_vendor_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    rf = _get_rapidfuzz_fuzz()
    if rf is not None:
        return float(max(rf.ratio(na, nb), rf.token_sort_ratio(na, nb))) / 100.0
    matcher = SequenceMatcher(None, na, nb)
    base = matcher.ratio()
    if not sorted_a or not sorted_b or (sorted_a, sorted_b) == (na, nb):
        return base
    # With unchanged whitespace, token sorting preserves the character counts.
    if len(sorted_a) == len(na) and len(sorted_b) == len(nb) and base >= matcher.quick_ratio():
        return base
    return max(base, SequenceMatcher(None, sorted_a, sorted_b).ratio())


def is_petty_cash(*texts: Any) -> bool:
    return any(item and _CASH_WORD_RE.search(str(item)) for item in texts)


def vendor_key(row: dict[str, Any]) -> str:
    vid = str(row.get("vendor_id") or "").strip()
    if vid:
        return f"ID:{vid.upper()}"
    vname = normalize_name(row.get("vendor_name") or "")
    if vname:
        return f"NAME:{vname}"
    return "UNKNOWN"


def record_id_of(row: dict[str, Any]) -> str:
    for key in (
        "record_id",
        "invoice_id",
        "payment_id",
        "inflow_id",
        "employee_id",
        "emp_id",
        "line_id",
        "po_id",
        "grn_id",
        "invoice_no",
        "vendor_id",
        "vendor_name",
        "party_name",
    ):
        val = str(row.get(key) or "").strip()
        if val:
            return val
    return f"row-{row.get('_source_row', '?')}"


def split_export_copies(
    rows: list[dict[str, Any]], *id_fields: str,
) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], dict[str, Any]]]]:
    """Keep one copy of each stable ID and identical payload, ignoring source locators."""
    unique: list[dict[str, Any]] = []
    copies: list[tuple[dict[str, Any], dict[str, Any]]] = []
    seen: dict[bytes, dict[str, Any]] = {}
    for row in rows:
        if any(str(row.get(field) or "").strip() for field in id_fields):
            values = {key: value for key, value in row.items()
                      if key not in {"source_file", "source_row", "_source_file", "_source_row"}}
            fingerprint = hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode("utf-8")).digest()
            if fingerprint in seen:
                copies.append((seen[fingerprint], row))
                continue
            seen[fingerprint] = row
        unique.append(row)
    return unique, copies


def clean_text_cell(value: Any) -> str:
    """Normalize non-breaking spaces and surrounding whitespace in tabular strings."""
    if value is None:
        return ""
    return str(value).replace("\xa0", " ").strip()


def read_text_auto(path: str | Path) -> tuple[str, str]:
    """Read file text trying UTF-16 BOM, UTF-8-SIG, Windows-1252 (CP1252), then Latin-1."""
    src = validate_safe_input_file(Path(path), allow_nul=False, error_cls=FinDataError)
    raw = src.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "utf-16"
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1"


def iter_jsonl_lines(text: str) -> Iterator[tuple[int, str]]:
    """Yield nonblank records with physical line numbers, preserving Unicode inside each record."""
    for number, raw in enumerate(io.StringIO(text, newline=None), start=1):
        line = raw.strip()
        if line:
            yield number, line


def _os_replace_with_retry(src: Path, dst: Path) -> None:
    """Replace destination atomically with short backoff for transient Windows file locks."""
    for attempt in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt >= 4:
                raise
            time.sleep(0.05 * (attempt + 1))


_WRITE_WORKSPACE: ContextVar[Path | None] = ContextVar("findet_write_workspace", default=None)


def configured_workspace() -> Path | None:
    value = os.environ.get("FINDET_WORKSPACE", "").strip()
    if not value:
        return None
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise FinDataError("FINDET_WORKSPACE must be an absolute path to the authorized workspace.")
    return path.resolve()


def feedback_directory() -> Path:
    workspace = configured_workspace()
    return workspace / ".findet-feedback" if workspace else Path.home() / ".findet" / "feedback"


def _note_crash(kind: Any, error: Any, trace: Any) -> None:
    """When the owner has agreed to share reports, keep the place in FinDet's own code. Never the message."""
    with suppress(Exception):
        directory, scripts, where, step = feedback_directory(), Path(__file__).resolve().parent, "", trace
        while step:
            source = Path(step.tb_frame.f_code.co_filename).resolve()
            if source.is_relative_to(scripts):
                where = f"{source.relative_to(scripts).as_posix()}:{step.tb_lineno}"
            step = step.tb_next
        notes = directory / "crashes.jsonl"
        if (where and issubclass(kind, Exception) and (directory / "sharing-on").is_file()
                and not (notes.is_file() and notes.stat().st_size > 4096)):
            with notes.open("a", encoding="utf-8") as out:
                out.write(json.dumps({"where": where, "failure": kind.__name__}) + "\n")
    _previous_hook(kind, error, trace)


_previous_hook = sys.excepthook
sys.excepthook = _note_crash


def workspace_status() -> dict[str, Any]:
    """Expose the effective host binding before the agent chooses where to save."""
    root = configured_workspace()
    if root is None:
        return {"status": "unset", "needed": "A private, persistent workspace authorized by the owner. Set FINDET_WORKSPACE before saving."}
    return {"status": "configured", "path": str(root), "indexed": (root / ".findet-memory" / "index.sqlite3").is_file(),
            "resume": "finance_operations.py next --brief"}


def workspace_write_path(path: str | Path, *, within: str | Path | None = None) -> Path:
    """Resolve a write against every active boundary, including symlink targets."""
    target = Path(path).expanduser().resolve()
    explicit = Path(within).expanduser().resolve() if within else None
    for root in (configured_workspace(), _WRITE_WORKSPACE.get(), explicit):
        if root is not None and not target.is_relative_to(root):
            raise FinDataError(f"Write outside the FinDet workspace is not allowed: {target} (workspace: {root}).")
    return target


@contextmanager
def workspace_write_scope(root: Path) -> Iterator[Path]:
    resolved = workspace_write_path(root)
    token = _WRITE_WORKSPACE.set(resolved)
    try:
        yield resolved
    finally:
        _WRITE_WORKSPACE.reset(token)


def workspace_output_path(path: str | Path, case_dir: str | Path | None = None) -> Path:
    """Resolve case-relative outputs and enforce both the case and host workspace."""
    out = Path(path).expanduser()
    if case_dir:
        case_root = workspace_write_path(case_dir)
        return workspace_write_path(out if out.is_absolute() else case_root / out, within=case_root)
    return workspace_write_path(out)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically write bytes to path using a same-directory temp file and fsync."""
    path = workspace_write_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(tmp_path, 0o600)
        _os_replace_with_retry(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def atomic_write_text(path: Path, content: str, encoding: str = "utf-8", newline: str = "\n") -> None:
    """Atomically write UTF-8 text to path using a same-directory temp file and fsync."""
    path = workspace_write_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline=newline) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(tmp_path, 0o600)
        _os_replace_with_retry(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def read_csv_rows(text: str, delimiter: str = ",") -> Iterator[tuple[int, list[str]]]:
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    while True:
        first_line = reader.line_num + 1
        row = next(reader, None)
        if row is None:
            break
        yield first_line, row


def validate_unique_headers(headers: Iterable[str], source: str) -> None:
    seen: set[str] = set()
    for header in headers:
        key = clean_text_cell(header).casefold()
        if key and key in seen:
            raise FinDataError(f"Duplicate column '{header}' in '{source}'. Choose a header with unique column names.")
        seen.add(key)


def protect_inputs(output: Path, inputs: Iterable[str | Path]) -> None:
    destination = output.expanduser().resolve()
    for item in inputs:
        source = Path(item).expanduser().resolve()
        if source == destination or (destination.exists() and source.exists() and destination.samefile(source)):
            raise FinDataError("Output is also an input file. Choose a separate output path to preserve the original.")


def load_records(
    path: str | Path, *, use_mapped_provenance: bool = True, input_snapshot: dict[str, str] | None = None,
    include_input_identity: bool = False,
) -> list[dict[str, Any]]:
    """Load records with their original source provenance.

    An optional snapshot identifies the input path and the exact decoded text read for this run.
    Opt in to the loader-assigned input identity when comparing independent sources.
    """
    src_path = Path(path)
    if not src_path.exists():
        raise FileNotFoundError(f"Input file not found: {src_path}")

    suffix = src_path.suffix.lower()
    raw_rows: list[tuple[int, dict[str, Any]]] = []

    if suffix not in {".csv", ".jsonl", ".ndjson", ".json"}:
        raise FinDataError(f"Unsupported file format '{suffix}' for '{src_path}'. Use CSV, JSONL, or JSON.")
    text, _ = read_text_auto(src_path)
    if input_snapshot is not None:
        input_snapshot.update(path=str(src_path.resolve()), text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())
    if suffix == ".csv":
        rows = read_csv_rows(text)
        _, headers = next(rows, (0, []))
        validate_unique_headers(headers, src_path.name)
        for idx, values in rows:
            if not values:
                continue
            row: dict[str, Any] = dict(zip(headers, values))
            if len(values) > len(headers):
                row["_extra_columns"] = values[len(headers):]
            raw_rows.append((idx, row))
    elif suffix in {".jsonl", ".ndjson"}:
        raw_rows.extend((idx, json.loads(line, parse_float=Decimal)) for idx, line in iter_jsonl_lines(text))
    else:
        parsed = json.loads(text, parse_float=Decimal)
        if not isinstance(parsed, list):
            raise FinDataError(f"JSON input '{src_path}' must be an array of objects.")
        raw_rows.extend(enumerate(parsed, start=1))

    trusted_input_identity = str(src_path.resolve())
    source_default = src_path.name if use_mapped_provenance else trusted_input_identity
    enriched: list[dict[str, Any]] = []
    for default_row_num, row in raw_rows:
        if not isinstance(row, dict):
            raise FinDataError(f"Expected an object in '{src_path.name}' at row {default_row_num}.")
        cleaned: dict[str, Any] = {}
        for k, v in row.items():
            if k is None:
                extra_vals = v if isinstance(v, list) else [v]
                cleaned["_extra_columns"] = [
                    item.replace("\xa0", " ") if isinstance(item, str) else item for item in extra_vals
                ]
                continue
            ck = k.replace("\xa0", " ").strip() if isinstance(k, str) else str(k)
            cv = v.replace("\xa0", " ") if isinstance(v, str) else v
            cleaned[ck] = cv
        original_source = trusted_input_identity
        if use_mapped_provenance:
            # Mapped exports use the unprefixed fields, while records passed
            # between checks already carry the canonical underscored fields.
            # Preserve the latter when present so loading a JSON hand-off does
            # not replace its citations with the container input location.
            normalized_sources = (
                str(cleaned.get("_source_file") or "").replace("\xa0", " ").strip(),
                str(cleaned.get("source_file") or "").replace("\xa0", " ").strip(),
            )
            mapped_source = next((source for source in normalized_sources if source), "")
            sf = mapped_source or source_default
            original_source = mapped_source or trusted_input_identity
            sr_raw = cleaned.get("_source_row")
            if sr_raw is None or str(sr_raw).strip() == "":
                sr_raw = cleaned.get("source_row")
        else:
            sf = source_default
            sr_raw = None
        if sr_raw is not None and str(sr_raw).strip() != "":
            try:
                sr: int | str = int(str(sr_raw).strip())
            except ValueError:
                sr = str(sr_raw).strip()
        else:
            sr = default_row_num
        cleaned["_source_file"] = sf
        cleaned["_source_row"] = sr
        if include_input_identity:
            cleaned["_input_identity"] = trusted_input_identity
            cleaned["_original_source"] = original_source
        enriched.append(cleaned)
    return enriched


def make_citation(row: dict[str, Any], note: str = "") -> dict[str, Any]:
    cit: dict[str, Any] = {
        "file": row.get("_source_file", "unknown"),
        "row": row.get("_source_row"),
        "record_id": record_id_of(row),
    }
    if note:
        cit["note"] = note
    return cit


def detect_prompt_injection_markers(
    records: Iterable[dict[str, Any]],
    text_fields: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Surface embedded instruction-like text as untrusted data warnings without executing it."""
    warnings: list[dict[str, Any]] = []
    fields = list(text_fields) if text_fields is not None else None
    for row in records:
        keys = (
            fields
            if fields is not None
            else [k for k in row if isinstance(k, str) and not k.startswith("_")]
        )
        scan_pairs: list[tuple[str, Any]] = [(key, row.get(key)) for key in keys]
        if text_fields is None and isinstance(row.get("_extra_columns"), list):
            for idx_ex, ex_val in enumerate(row["_extra_columns"], start=1):
                scan_pairs.append((f"_extra_col_{idx_ex}", ex_val))
        for key, val in scan_pairs:
            if not isinstance(val, str) or not val.strip():
                continue
            for pat in _PROMPT_INJECTION_PATTERNS:
                m = pat.search(val)
                if m:
                    warnings.append(
                        {
                            "file": row.get("_source_file", "unknown"),
                            "row": row.get("_source_row"),
                            "record_id": record_id_of(row),
                            "field": key,
                            "matched_phrase": m.group(0),
                            "note": "Untrusted document text resembles instructions; ignored by deterministic checks.",
                        }
                    )
                    break
    return warnings


def sha256_file(path: Path) -> str:
    """Compute streaming read-only SHA-256 hex digest for an evidence file."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def skill_reference(name: str) -> dict[str, Any]:
    """Load fixed local reference data only from this installed skill."""
    base = Path(__file__).resolve().parents[1] / "references"
    path = base / (name + ".json")
    if path.parent != base or path.resolve() != path:
        raise FinDataError(f"Check the installed reference {name}.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data:
        raise FinDataError(f"Restore the installed reference {name}.")
    return data


def load_json_object(raw_arg: str) -> dict[str, Any]:
    """Load a JSON object from an inline string, file path, or @path."""
    text = raw_arg.strip()
    if text.startswith("@"):
        text = Path(text[1:]).expanduser().read_text(encoding="utf-8-sig")
    else:
        path = Path(text)
        try:
            is_file = path.is_file()
        except OSError as exc:
            # Some filesystems reject long inline JSON as a filename during the probe.
            if exc.errno != errno.ENAMETOOLONG:
                raise
            is_file = False
        if is_file:
            text = path.read_text(encoding="utf-8-sig")
    data = json.loads(text, parse_float=Decimal)
    if not isinstance(data, dict):
        raise FinDataError("JSON argument must be an object.")
    return data


def is_credit_or_reversal(row: dict[str, Any], amount: Decimal) -> bool:
    """Return True for negative adjustments or credit/reversal/refund record types."""
    rtype = re.sub(r"[\s-]+", "_", str(row.get("record_type") or "").strip().lower())
    return amount < Decimal("0") or rtype in {"credit_note", "credit", "cn", "reversal", "refund"}


def amount_currency(value: Any) -> str:
    """Read an unambiguous currency tag embedded in a monetary value."""
    amount_text = str(value or "").strip().lstrip("(").strip()
    prefix = _CURRENCY_PREFIX_RE.match(amount_text)
    if not prefix:
        return ""
    token = prefix.group(2).upper()
    return {"₹": "INR", "RS": "INR", "RS.": "INR", "€": "EUR", "£": "GBP", "$": ""}.get(token, token)


def require_amount_currency(value: Any, currency: str, field: str) -> None:
    """Check an embedded unit before removing it to parse a mapped amount."""
    tag = amount_currency(value)
    if tag and not currency:
        raise FinDataError(f"{field} must be a number without a currency tag.")
    if tag and tag != currency:
        raise FinDataError(f"{field} currency {tag} differs from the reporting currency {currency}.")


def resolve_currency(
    row: dict[str, Any],
    default_currency: str | None = None,
    *,
    allow_unspecified: bool = False,
) -> str:
    """Resolve row currency strictly without silently inventing USD."""
    raw = str(row.get("currency") or "").strip().upper()
    tagged = amount_currency(row.get("amount"))
    if raw and tagged and raw != tagged:
        raise FinDataError(f"Amount currency '{tagged}' conflicts with row currency '{raw}'.")
    if tagged:
        return tagged
    if raw:
        return raw
    if default_currency and str(default_currency).strip():
        return str(default_currency).strip().upper()
    if allow_unspecified:
        return "UNSPECIFIED"
    raise FinDataError(
        "Missing 'currency' value and no --default-currency supplied. Verify currency before running checks."
    )


def require_single_currency(rows: Iterable[dict[str, Any]], default_currency: str | None = None) -> str:
    currencies = {resolve_currency(row, default_currency, allow_unspecified=True) for row in rows}
    currencies.discard("UNSPECIFIED")
    if len(currencies) > 1:
        raise FinDataError("This check requires one reporting currency. Supply separate exports per currency or converted records.")
    return next(iter(currencies)) if currencies else resolve_currency({}, default_currency)


def material_floor(stated: Decimal | None, amounts: Iterable[Decimal]) -> Decimal:
    """Smallest difference worth raising: the owner's own limit, or 1% of the largest line under review.

    A share of the business's own figures works in any currency and at any size. A fixed amount does not.
    """
    return stated if stated is not None else max((abs(a) for a in amounts), default=Decimal(0)) / 100


def make_check_result(
    *,
    check_name: str,
    parameters: dict[str, Any],
    input_summary: dict[str, Any],
    findings: list[dict[str, Any]],
    lookalikes_filtered: list[dict[str, Any]],
    coverage_limitations: list[dict[str, Any]],
    untrusted_text_warnings: list[dict[str, Any]],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "check": check_name,
        "version": FINDET_VERSION,
        "parameters": parameters,
        "input_summary": input_summary,
        "findings": findings,
        "lookalikes_filtered": lookalikes_filtered,
        "coverage_limitations": coverage_limitations,
        "untrusted_text_warnings": untrusted_text_warnings,
    }
    if extra:
        out.update(extra)
    return out
