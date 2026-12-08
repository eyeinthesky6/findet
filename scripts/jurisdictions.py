"""Composable jurisdiction resolution and isolation helpers (IN, UK, UAE, US).

Rules:
1. Never infer statutory jurisdiction from currency or practitioner location alone.
2. Activate a jurisdiction only from explicit profile/CLI configuration or
   explicit entity/tax-registration proof in authorized records.
3. Keep each jurisdiction's checks independent so one jurisdiction never blocks
   or contaminates another.
"""

from __future__ import annotations

import re
from typing import Any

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
    "UNITED STATES": "US",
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
