#!/usr/bin/env python3
"""Cross-month company profile and declarative custom check recipe manager.

Stores reusable local company defaults (currency, FY start, accounting system,
saved map_table presets, verified benign exceptions, and user-approved custom
check recipes) outside Git and cloud-synced folders.

Uses Python 3.9+ standard library only and shares FinDet's private-dir guard and
atomic JSON writer from `case_manager.py`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import (
    SCHEMA_VERSION,
    CaseError,
    atomic_write_json,
    check_safe_private_dir,
    dir_lock,
    read_json,
    utc_now,
)
from jurisdictions import normalize_jurisdiction, normalize_jurisdiction_list
from checks.asset_continuity import CONTINUITY_WINDOWS, parse_continuity_window
from finmath import FinDataError, load_json_object, parse_decimal, workspace_write_path

VALID_EXCEPTION_KINDS = ("recurring_vendor", "approved_shared_bank", "approved_rate", "other")
VALID_RULE_TYPES = (
    "max_amount",
    "max_daily_per_group",
    "disallowed_weekdays",
    "required_fields",
    "fee_ratio_bounds",
)
VALID_WEEKDAYS = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"}
VALID_SIGN_MODES = {"debit_positive", "credit_positive"}
_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")


def _validate_slug(name: str, label: str = "name") -> str:
    clean = str(name or "").strip()
    if not _SLUG_RE.match(clean):
        raise CaseError(f"Invalid {label} '{name}'. Use 1-64 alphanumeric, '-' or '_' characters.")
    return clean


def _ensure_profile(profile_dir: Path) -> Path:
    pfile = profile_dir / "profile.json"
    if not pfile.exists():
        raise CaseError(f"Profile not initialized at '{profile_dir}' (missing profile.json).")
    return pfile


def load_profile(profile_dir: Path) -> dict[str, Any]:
    """Load and validate an initialized company profile from profile_dir."""
    resolved = Path(profile_dir).expanduser()
    pfile = _ensure_profile(resolved)
    doc = read_json(pfile)
    if not isinstance(doc, dict):
        raise CaseError(f"Profile at '{pfile}' must be a JSON object.")
    return doc


def validate_recipe_doc(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Strictly validate declarative custom rules (never executes arbitrary code)."""
    raw_rules = doc.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise CaseError("Recipe JSON must contain a non-empty 'rules' list.")

    validated: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, rule in enumerate(raw_rules):
        if not isinstance(rule, dict):
            raise CaseError(f"Rule[{idx}] must be an object.")
        rtype = str(rule.get("type") or "").strip()
        if rtype not in VALID_RULE_TYPES:
            raise CaseError(f"Rule[{idx}] invalid type '{rtype}'. Must be one of {VALID_RULE_TYPES}.")
        rid = str(rule.get("id") or f"R-{idx + 1:02d}").strip()
        if not rid or rid in seen_ids:
            raise CaseError(f"Rule[{idx}] duplicate or empty rule id '{rid}'.")
        seen_ids.add(rid)
        out = dict(rule)
        out["id"] = rid
        out["type"] = rtype

        if rtype == "max_amount":
            limit = parse_decimal(rule.get("limit"), f"rule[{idx}].limit")
            if limit < Decimal("0"):
                raise CaseError(f"Rule[{idx}] max_amount limit cannot be negative.")
            out["limit"] = format(limit, "f")
        elif rtype == "max_daily_per_group":
            limit = parse_decimal(rule.get("limit"), f"rule[{idx}].limit")
            if limit < Decimal("0"):
                raise CaseError(f"Rule[{idx}] max_daily_per_group limit cannot be negative.")
            if not str(rule.get("group_field") or "").strip():
                raise CaseError(f"Rule[{idx}] max_daily_per_group requires 'group_field'.")
            out["limit"] = format(limit, "f")
        elif rtype == "disallowed_weekdays":
            days = rule.get("weekdays") or []
            if not isinstance(days, list) or not days or not all(d in VALID_WEEKDAYS for d in days):
                raise CaseError(f"Rule[{idx}] disallowed_weekdays requires subset of {sorted(VALID_WEEKDAYS)}.")
        elif rtype == "required_fields":
            fields = rule.get("fields") or []
            if not isinstance(fields, list) or not fields or not all(isinstance(f, str) and f.strip() for f in fields):
                raise CaseError(f"Rule[{idx}] required_fields requires non-empty list of non-empty field names.")
        elif rtype == "fee_ratio_bounds":
            max_ratio = parse_decimal(rule.get("max_ratio"), f"rule[{idx}].max_ratio")
            if max_ratio <= Decimal("0") or max_ratio >= Decimal("1"):
                raise CaseError(f"Rule[{idx}] max_ratio must be between 0 and 1.")
            out["max_ratio"] = format(max_ratio, "f")
            if rule.get("tolerance") not in (None, ""):
                tol = parse_decimal(rule.get("tolerance"), f"rule[{idx}].tolerance")
                if tol < Decimal("0"):
                    raise CaseError(f"Rule[{idx}] tolerance cannot be negative.")
                out["tolerance"] = format(tol, "f")

        validated.append(out)
    return validated


def cmd_init(args: argparse.Namespace) -> dict[str, Any]:
    company = str(args.company or "").strip()
    currency = str(args.currency or "").strip().upper()
    if not company:
        raise CaseError("Company name cannot be empty.")
    if not currency:
        raise CaseError("Currency cannot be empty.")
    if not (1 <= int(args.fy_start_month) <= 12):
        raise CaseError(f"Invalid fy_start_month '{args.fy_start_month}'. Must be 1..12.")

    profile_dir = Path(args.profile_dir).expanduser()
    warnings = check_safe_private_dir(profile_dir, allow_non_private=args.allow_non_private_dir)
    if (profile_dir / "profile.json").exists():
        raise CaseError(f"Profile already exists at '{profile_dir}'.")

    thresh = parse_decimal(args.approval_threshold, "approval_threshold") if args.approval_threshold else None
    if thresh is not None and thresh <= Decimal("0"):
        raise CaseError("approval_threshold must be greater than 0.")
    now = utc_now()
    with dir_lock(profile_dir):
        if (profile_dir / "profile.json").exists():
            raise CaseError(f"Profile already exists at '{profile_dir}'.")
        profile_dir.mkdir(parents=True, exist_ok=True)
        workspace_write_path(profile_dir / "recipes").mkdir(exist_ok=True)

        payload = {
            "schema_version": SCHEMA_VERSION,
            "company": company,
            "currency": currency,
            "jurisdictions": normalize_jurisdiction_list(getattr(args, "jurisdictions", "")),
            "entities": [],
            "fy_start_month": int(args.fy_start_month),
            "accounting_system": str(args.accounting_system or "").strip() or "Unknown",
            "approval_threshold": format(thresh, "f") if thresh is not None else None,
            "allow_non_private_dir": bool(args.allow_non_private_dir),
            "mappings": {},
            "benign_exceptions": [],
            "recipes": [],
            "investigation_thresholds": {},
            "created_at": now,
            "updated_at": now,
        }
        atomic_write_json(profile_dir / "profile.json", payload)
    return {
        "status": "initialized",
        "profile_dir": str(profile_dir.resolve()),
        "company": payload["company"],
        "currency": payload["currency"],
        "jurisdictions": payload["jurisdictions"],
        "warnings": warnings,
    }


def _validate_mapping_preset(cfg: dict[str, Any]) -> None:
    if not isinstance(cfg.get("columns"), dict) or not cfg["columns"]:
        raise CaseError("Mapping preset config must include non-empty 'columns' dictionary.")
    if "pdf_password" in cfg:
        raise CaseError("Refusing to store plaintext 'pdf_password' inside profile preset.")
    if "skip_rows" in cfg and cfg["skip_rows"] is not None:
        sr = cfg["skip_rows"]
        if isinstance(sr, bool) or not isinstance(sr, int) or sr < 0:
            raise CaseError("Preset 'skip_rows' must be a non-negative integer.")
    if (
        "debit_credit_sign" in cfg
        and cfg["debit_credit_sign"]
        and str(cfg["debit_credit_sign"]).strip() not in VALID_SIGN_MODES
    ):
        raise CaseError(f"Preset 'debit_credit_sign' must be one of {sorted(VALID_SIGN_MODES)}.")
    for list_key in ("date_col", "excel_date_col", "require_cols"):
        if list_key in cfg and cfg[list_key] is not None:
            vals = cfg[list_key]
            if not isinstance(vals, list) or not all(isinstance(x, str) and x.strip() for x in vals):
                raise CaseError(f"Preset '{list_key}' must be a list of non-empty strings.")


def cmd_save_mapping(args: argparse.Namespace) -> dict[str, Any]:
    profile_dir = Path(args.profile_dir).expanduser()
    pfile = _ensure_profile(profile_dir)
    preset_name = _validate_slug(args.name, "preset name")
    cfg = load_json_object(args.config_json)
    _validate_mapping_preset(cfg)

    with dir_lock(profile_dir):
        profile = read_json(pfile)
        mappings = profile.setdefault("mappings", {})
        cfg_entry = dict(cfg)
        cfg_entry["updated_at"] = utc_now()
        mappings[preset_name] = cfg_entry
        profile["updated_at"] = utc_now()
        atomic_write_json(pfile, profile)
        return {"status": "saved_mapping", "preset": preset_name, "config": cfg_entry}


def cmd_add_exception(args: argparse.Namespace) -> dict[str, Any]:
    profile_dir = Path(args.profile_dir).expanduser()
    pfile = _ensure_profile(profile_dir)
    subject = str(args.subject or "").strip()
    reason = str(args.reason or "").strip()
    approved_by = str(args.approved_by or "").strip()
    if not subject or not reason or not approved_by:
        raise CaseError("Exception requires non-empty --subject, --reason, and --approved-by.")
    with dir_lock(profile_dir):
        profile = read_json(pfile)
        ex_list: list[dict[str, Any]] = profile.setdefault("benign_exceptions", [])
        used_ex_ids = {str(ex.get("id") or "").strip() for ex in ex_list}
        seq = len(ex_list) + 1
        while f"EX-{seq:03d}" in used_ex_ids:
            seq += 1
        entry = {
            "id": f"EX-{seq:03d}",
            "kind": args.kind,
            "subject": subject,
            "reason": reason,
            "approved_by": approved_by,
            "recorded_at": utc_now(),
        }
        ex_list.append(entry)
        profile["updated_at"] = utc_now()
        atomic_write_json(pfile, profile)
        return entry


def cmd_save_recipe(args: argparse.Namespace) -> dict[str, Any]:
    profile_dir = Path(args.profile_dir).expanduser()
    pfile = _ensure_profile(profile_dir)
    recipe_name = _validate_slug(args.name, "recipe name")
    raw_doc = load_json_object(args.rule_json)
    rules = validate_recipe_doc(raw_doc)

    with dir_lock(profile_dir):
        profile = read_json(pfile)
        now = utc_now()
        meta_list: list[dict[str, Any]] = profile.setdefault("recipes", [])
        existing = next((r for r in meta_list if r.get("name") == recipe_name), None)
        recipe_path = profile_dir / "recipes" / f"{recipe_name}.json"
        created_at = (existing or {}).get("created_at")
        if not created_at and recipe_path.is_file():
            try:
                created_at = read_json(recipe_path).get("created_at")
            except (CaseError, json.JSONDecodeError, OSError):
                created_at = None
        created_at = str(created_at or now)
        recipe_doc = {
            "schema_version": SCHEMA_VERSION,
            "name": recipe_name,
            "description": args.description,
            "approved_by": args.approved_by or "",
            "created_at": created_at,
            "updated_at": now,
            "rules": rules,
        }
        atomic_write_json(recipe_path, recipe_doc)

        meta_entry = {
            "name": recipe_name,
            "description": args.description,
            "approved_by": args.approved_by or "",
            "rule_count": len(rules),
            "path": str(recipe_path.resolve()),
            "created_at": created_at,
            "updated_at": now,
        }
        if existing is not None:
            meta_list[meta_list.index(existing)] = meta_entry
        else:
            meta_list.append(meta_entry)
        profile["updated_at"] = now
        atomic_write_json(pfile, profile)
        return {"status": "saved_recipe", "recipe_path": str(recipe_path.resolve()), "rule_count": len(rules)}


def cmd_show(args: argparse.Namespace) -> dict[str, Any]:
    profile_dir = Path(args.profile_dir).expanduser()
    pfile = _ensure_profile(profile_dir)
    profile = read_json(pfile)
    return {
        "profile_dir": str(profile_dir.resolve()),
        "company": profile.get("company"),
        "currency": profile.get("currency"),
        "jurisdictions": profile.get("jurisdictions") or [],
        "entities": profile.get("entities") or [],
        "fy_start_month": profile.get("fy_start_month"),
        "accounting_system": profile.get("accounting_system"),
        "approval_threshold": profile.get("approval_threshold"),
        "saved_mappings": sorted((profile.get("mappings") or {}).keys()),
        "benign_exceptions_count": len(profile.get("benign_exceptions") or []),
        "benign_exceptions": profile.get("benign_exceptions") or [],
        "recipes": profile.get("recipes") or [],
        "investigation_thresholds": profile.get("investigation_thresholds") or {},
    }


def cmd_set_jurisdictions(args: argparse.Namespace) -> dict[str, Any]:
    """Set active jurisdictions and optional multi-entity registry on a profile."""
    profile_dir = Path(args.profile_dir).expanduser()
    pfile = _ensure_profile(profile_dir)
    jurisdictions = normalize_jurisdiction_list(args.jurisdictions)
    entities: list[dict[str, Any]] | None = None
    if getattr(args, "entities_json", ""):
        raw = str(args.entities_json).strip()
        parsed = json.loads(Path(raw).read_text(encoding="utf-8-sig")) if Path(raw).is_file() else json.loads(raw)
        if not isinstance(parsed, list):
            raise CaseError("--entities-json must be a JSON list of entity objects.")
        entities = []
        for idx, item in enumerate(parsed):
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                raise CaseError(f"entities[{idx}] must be an object with 'name'.")
            jur = normalize_jurisdiction(str(item.get("jurisdiction") or ""))
            if jur not in jurisdictions:
                jurisdictions.append(jur)
            entities.append({
                "entity_id": str(item.get("entity_id") or f"E-{idx + 1}").strip(),
                "name": str(item["name"]).strip(),
                "jurisdiction": jur,
                "currency": str(item.get("currency") or "").strip().upper(),
                "tax_id": str(item.get("tax_id") or "").strip(),
                "regime": str(item.get("regime") or "").strip(),
            })
    with dir_lock(profile_dir):
        profile = read_json(pfile)
        profile["jurisdictions"] = jurisdictions
        if entities is not None:
            profile["entities"] = entities
        profile["updated_at"] = utc_now()
        atomic_write_json(pfile, profile)
    return {
        "status": "saved_jurisdictions",
        "jurisdictions": profile["jurisdictions"],
        "entities": profile.get("entities") or [],
    }


VALID_COA_ROLES = frozenset({
    "cash_bank",
    "capex",
    "cogs",
    "suspense",
    "intercompany",
    "inventory",
    "retained_earnings",
    "drawings_dividends",
    "contra_asset",
    "contra_liability",
    "contra_revenue",
    "contra_expense",
    "depreciation",
    "accrual",
    "reversal",
    "normal",
})


def cmd_save_coa_map(args: argparse.Namespace) -> dict[str, Any]:
    profile_dir = Path(args.profile_dir).expanduser()
    pfile = _ensure_profile(profile_dir)
    raw_doc = load_json_object(args.coa_map_json)
    if not isinstance(raw_doc, dict):
        raise CaseError("COA map JSON must be an object mapping account_name -> role.")
    profile = read_json(pfile)
    coa_roles: dict[str, str] = dict(profile.get("coa_roles") or {})
    for raw_name, raw_role in raw_doc.items():
        norm_name = " ".join(str(raw_name or "").strip().lower().split())
        role = str(raw_role or "").strip().lower().replace(" ", "_").replace("-", "_")
        if not norm_name:
            raise CaseError("COA map account name cannot be empty.")
        if role not in VALID_COA_ROLES:
            raise CaseError(f"Unsupported COA role '{raw_role}'. Valid: {sorted(VALID_COA_ROLES)}")
        coa_roles[norm_name] = role
    profile["coa_roles"] = coa_roles
    profile["updated_at"] = utc_now()
    atomic_write_json(pfile, profile)
    return {"status": "coa_map_saved", "profile_dir": str(profile_dir.resolve()), "coa_roles_count": len(coa_roles)}


def cmd_set_thresholds(args: argparse.Namespace) -> dict[str, Any]:
    profile_dir = Path(args.profile_dir).expanduser()
    pfile = _ensure_profile(profile_dir)
    raw_doc = load_json_object(args.thresholds_json)
    if not isinstance(raw_doc, dict):
        raise CaseError("Thresholds JSON must be an object.")
    validated: dict[str, Any] = {}
    for k, v in raw_doc.items():
        if k in (
            "spend_spike_pct",
            "min_spike_amount",
            "cash_daily_limit",
            "cash_receipt_daily_limit",
            "concentration_alert_pct",
            "flux_min_amount",
            "flux_pct",
            "capex_jump_pct",
            "mom_min_amount",
            "mom_spike_pct",
            "min_variance_amount",
            "variance_pct",
            "rpt_rate_dev_pct",
            "rbi_bank_rate_pct",
            "dp_margin_pct",
        ):
            d = parse_decimal(v, k)
            if d < Decimal("0"):
                raise CaseError(f"Threshold '{k}' cannot be negative.")
            validated[k] = format(d, "f")
        elif k in CONTINUITY_WINDOWS:
            validated[k] = parse_continuity_window(v, k)
        elif k in ("overdue_alert_days", "benford_min_sample_size", "round_trip_window_days"):
            try:
                iv = int(v)
            except (ValueError, TypeError):
                raise CaseError(f"Threshold '{k}' must be an integer.") from None
            if iv < 1:
                raise CaseError(f"Threshold '{k}' must be >= 1.")
            validated[k] = iv
        else:
            raise CaseError(
                f"Unsupported threshold key '{k}'. Supported keys: spend_spike_pct, min_spike_amount, "
                "cash_daily_limit, cash_receipt_daily_limit, concentration_alert_pct, flux_min_amount, flux_pct, "
                "capex_jump_pct, mom_min_amount, mom_spike_pct, min_variance_amount, variance_pct, "
                "rpt_rate_dev_pct, rbi_bank_rate_pct, dp_margin_pct, overdue_alert_days, "
                "benford_min_sample_size, round_trip_window_days, asset_idle_days, critical_payable_horizon_days."
            )

    with dir_lock(profile_dir):
        profile = read_json(pfile)
        cur_th = profile.setdefault("investigation_thresholds", {})
        cur_th.update(validated)
        profile["updated_at"] = utc_now()
        atomic_write_json(pfile, profile)
        return {"status": "saved_thresholds", "investigation_thresholds": profile["investigation_thresholds"]}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage persistent cross-month FinDet company profiles.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a private company finance profile.")
    p_init.add_argument("--profile-dir", required=True)
    p_init.add_argument("--company", required=True)
    p_init.add_argument("--currency", required=True)
    p_init.add_argument("--fy-start-month", type=int, default=4)
    p_init.add_argument("--accounting-system", default="Tally Prime")
    p_init.add_argument("--approval-threshold", default="")
    p_init.add_argument("--jurisdictions", default="", help="Optional comma-separated jurisdictions (IN, UK, AE, US).")
    p_init.add_argument("--allow-non-private-dir", action="store_true")

    p_map = sub.add_parser("save-mapping", help="Save a reusable map_table.py column/format preset.")
    p_map.add_argument("--profile-dir", required=True)
    p_map.add_argument("--name", required=True)
    p_map.add_argument("--config-json", required=True)

    p_exc = sub.add_parser("add-exception", help="Record an approved recurring/benign exception.")
    p_exc.add_argument("--profile-dir", required=True)
    p_exc.add_argument("--kind", required=True, choices=VALID_EXCEPTION_KINDS)
    p_exc.add_argument("--subject", required=True)
    p_exc.add_argument("--reason", required=True)
    p_exc.add_argument("--approved-by", required=True)

    p_rec = sub.add_parser("save-recipe", help="Validate and save a declarative custom check recipe.")
    p_rec.add_argument("--profile-dir", required=True)
    p_rec.add_argument("--name", required=True)
    p_rec.add_argument("--description", required=True)
    p_rec.add_argument("--rule-json", required=True)
    p_rec.add_argument("--approved-by", default="")

    p_show = sub.add_parser("show", help="Display compact company memory summary.")
    p_show.add_argument("--profile-dir", required=True)
    p_show.add_argument("--json", action="store_true")

    p_th = sub.add_parser("set-thresholds", help="Set custom investigation and statutory thresholds for this profile.")
    p_th.add_argument("--profile-dir", required=True)
    p_th.add_argument("--thresholds-json", required=True, help="JSON string or file containing threshold key-values.")

    p_coa = sub.add_parser("save-coa-map", help="Save agent-classified Chart-of-Accounts & journal role mappings.")
    p_coa.add_argument("--profile-dir", required=True)
    p_coa.add_argument("--coa-map-json", required=True, help="JSON string or file mapping account_name -> role.")

    p_jur = sub.add_parser("set-jurisdictions", help="Set active jurisdictions and optional multi-entity registry.")
    p_jur.add_argument("--profile-dir", required=True)
    p_jur.add_argument("--jurisdictions", default="", help="Comma-separated jurisdictions (IN, UK, AE, US).")
    p_jur.add_argument("--entities-json", default="", help="Optional JSON string or file listing legal entities.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "init": cmd_init,
        "save-mapping": cmd_save_mapping,
        "add-exception": cmd_add_exception,
        "save-recipe": cmd_save_recipe,
        "show": cmd_show,
        "set-thresholds": cmd_set_thresholds,
        "save-coa-map": cmd_save_coa_map,
        "set-jurisdictions": cmd_set_jurisdictions,
    }
    try:
        res = dispatch[args.command](args)
    except (CaseError, FinDataError, FileNotFoundError, OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
