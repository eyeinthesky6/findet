"""Optional review questions. Only the private business model binds records to a pack."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from finmath import workspace_output_path
from security_guard import validate_safe_input_file

ROOT = Path(__file__).resolve().parents[1] / "references"
_ID = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_LIMIT = 32 * 1024


def catalog(workflows: set[str]) -> list[str]:
    return sorted(p.stem[5:] for p in ROOT.glob("pack-*.json")
                  if _ID.fullmatch(p.stem[5:]) and (not workflows or p.stem.split("-")[1] in workflows))


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate field in review pack.")
    return dict(pairs)


def _label(value: Any) -> bool:
    return isinstance(value, str) and bool(_ID.fullmatch(value))


def _text(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value.strip()) <= 600 and value.isprintable()


def inspect_pack(path: Path, workflows: set[str], *, bundled: bool = False) -> dict[str, Any]:
    """Read one small JSON file. Never follow pack links, import code or read business records."""
    from finance_close import WORKSTREAMS
    from finance_department import ROLES
    from finance_resources import _location

    if path.suffix != ".json" or str(path).startswith(("\\\\", "//")) or path.is_symlink():
        raise ValueError("Choose a local JSON review pack.")
    if bundled:
        if path.resolve().parent != ROOT:
            raise ValueError("Invalid bundled pack path.")
    else:
        path = workspace_output_path(path)
    src = validate_safe_input_file(path, max_bytes=_LIMIT, allow_nul=False, error_cls=ValueError)
    with src.open("rb") as handle:
        raw = handle.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        raise ValueError("Oversized review pack.")
    try:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object)
    except (RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid review pack JSON.") from exc
    fields = {"schema", "id", "version", "license", "source", "workflow", "tests"}
    if not isinstance(doc, dict) or doc.keys() != fields or doc["schema"] != "findet-review/v1":
        raise ValueError("Use the FinDet review schema without extra fields.")
    if (not _label(doc["id"]) or not _label(doc["workflow"]) or doc["workflow"] not in workflows
            or "-" in doc["workflow"] or not doc["id"].startswith(doc["workflow"] + "-") or type(doc["version"]) is not int
            or not 1 <= doc["version"] <= 999999 or not _text(doc["license"]) or not _text(doc["source"])):
        raise ValueError("Invalid pack identity, workflow, source or version.")
    if not _location(doc["source"]).startswith("https://"):
        raise ValueError("Supply a public HTTPS reference without credentials.")
    if not isinstance(doc["tests"], list) or not 1 <= len(doc["tests"]) <= 12:
        raise ValueError("Provide one to twelve tests.")
    seen = set()
    for row in doc["tests"]:
        if (not isinstance(row, dict) or row.keys() != {"id", "role", "module", "records", "question", "compare", "ordinary"}
                or not _label(row["id"]) or row["id"] in seen or not _label(row["role"]) or row["role"] not in ROLES
                or not all(_text(row[k]) for k in ("question", "compare", "ordinary"))):
            raise ValueError("Invalid test, duplicate test ID or unknown department.")
        seen.add(row["id"])
        names = row["records"]
        if (not isinstance(names, list) or not 1 <= len(names) <= 16 or not all(map(_label, names))
                or len(names) != len(set(names))):
            raise ValueError("Use unique record roles.")
        name = row["module"]
        if name is not None:
            if not _label(name) or name not in ROLES[row["role"]].workstreams:
                raise ValueError("Unknown check for this department.")
            spec = WORKSTREAMS[name]
            if not set(spec.required) <= set(names) <= set(spec.required + spec.optional):
                raise ValueError("Record roles must match the installed check inputs.")
    return {"origin": "bundled" if bundled else "untrusted_local", "planning_only": True,
            "sha256": hashlib.sha256(raw).hexdigest(), **doc}


def _bind(pack: dict[str, Any], choice: dict[str, Any], flow: dict[str, Any], gaps: dict[str, str]) -> dict[str, Any]:
    aliases = choice.get("map", {})
    available = {k for row in pack["tests"] for k in row["records"]}
    if (not isinstance(aliases, dict) or not aliases.keys() <= available or not all(_label(k) for k in aliases.values())):
        raise ValueError("Check the private mapping for this pack.")
    tests = []
    for row in pack["tests"]:
        records = {}
        missing = []
        for field in row["records"]:
            key = aliases.get(field, field)
            if key not in flow["records"] or key in gaps:
                missing.append({"role": key, "gap": gaps.get(key, "No confirmed record.")})
            else:
                records[field] = flow["records"][key]
        if len(set(records.values())) != len(records):
            raise ValueError("Check for reused evidence across record roles.")
        state = "missing_evidence" if missing else "review_mapping" if row["module"] else "manual_review"
        tests.append({**row, "state": state, "references": records, "missing": missing})
    return {**pack, "tests": tests}


def attach(flows: list[dict[str, Any]], model: dict[str, Any], workflows: set[str], files: list[Path]) -> list[str]:
    """A bad optional pack cannot discard the baseline plan or another flow."""
    errors = []
    bundled = set(catalog(set()))
    local: dict[str, dict[str, Any]] = {}
    for path in files:
        try:
            doc = inspect_pack(path, workflows)
            if doc["id"] in bundled or doc["id"] in local:
                raise ValueError("Duplicate or reserved pack ID.")
            local[doc["id"]] = doc
        except (ValueError, OSError) as exc:
            errors.append(f"{path.name}: {exc}")
    configs = {f["id"].strip(): f for f in model["flows"]}
    for flow in flows:
        config = configs[flow["id"]]
        flow["available_packs"] = sorted(k for k in bundled if k.startswith(flow["workflow"] + "-"))
        if "packs" not in config:
            continue
        choices = config["packs"]
        if not isinstance(choices, list):
            errors.append(f"{flow['id']}: supply a list of review packs.")
            continue
        used = set()
        flow["pack_reviews"] = []
        for choice in choices:
            try:
                if not isinstance(choice, dict) or choice.keys() - {"id", "sha256", "map"} or not _label(choice.get("id")):
                    raise ValueError("Invalid pack selection.")
                key = choice["id"]
                if key in used:
                    raise ValueError("Repeated pack selection.")
                if key in bundled:
                    doc = inspect_pack(ROOT / f"pack-{key}.json", workflows, bundled=True)
                    if doc["id"] != key:
                        raise ValueError("Installed pack name does not match its ID.")
                elif key in local:
                    doc = local[key]
                else:
                    raise ValueError(f"Missing pack {key}. Review the uncovered process.")
                if (key in local or "sha256" in choice) and choice.get("sha256") != doc["sha256"]:
                    raise ValueError(f"Review and pin the exact content of {key} before use.")
                if doc["workflow"] != flow["workflow"]:
                    raise ValueError(f"{key} belongs to a different workflow.")
                flow["pack_reviews"].append(_bind(doc, choice, flow, config.get("record_gaps", {})))
                used.add(key)
            except (OSError, ValueError) as exc:
                errors.append(f"{flow['id']}: {exc}")
    return errors
