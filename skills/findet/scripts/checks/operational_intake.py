"""Validate agent-prepared observations against original business evidence."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from checks.operational_review import APPROVAL_SCENARIOS, RULES
from document_evidence import normalized_excerpt, read_document_lines
from finmath import FinDataError, load_json_object, parse_date, parse_decimal, sha256_file
from incidents import has_independent_operational_sources, incident_key, incident_reference


def load_operational_packet(
    packet: Path, case_dir: Path, *, date_format: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]], list[str]]:
    """Preserve original provenance and isolate unsupported observations from usable ones."""
    manifest = load_json_object("@" + str(case_dir / "evidence-manifest.json"))
    evidence = {entry["evidence_id"]: entry for entry in manifest.get("evidence", [])}
    observations = load_json_object("@" + str(packet)).get("observations")
    if not isinstance(observations, list) or not observations:
        raise FinDataError("The operational evidence packet needs a non-empty observations array.")

    claims: list[dict[str, Any]] = []
    proofs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    coverage: list[dict[str, str]] = []
    originals: dict[Path, str] = {}
    source_inputs: set[Path] = set()
    readings: dict[tuple[Path, str], dict[str, str]] = {}
    claim_sources: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    ambiguous_claims = set()
    for index, observation in enumerate(observations, 1):
        try:
            row, source, role = _ground_observation(observation, evidence, source_inputs, originals, readings, date_format)
        except (FinDataError, OSError, ValueError, TypeError) as exc:
            coverage.append({
                "kind": "unverified_document_observation",
                "detail": f"Evidence packet observation {index} was skipped. {exc}",
            })
            continue
        if role == "claim":
            claims.append(row)
            claim_key = (*incident_key(row), row["scenario"])
            if claim_key in claim_sources:
                ambiguous_claims.add(claim_key)
            claim_sources[claim_key] = source
        else:
            proofs.append((row, source))

    for path, expected_hash in originals.items():
        if sha256_file(path) != expected_hash:
            raise FinDataError(f"The registered document {path.name} changed during preparation.")

    for _, _, event, scenario in sorted(ambiguous_claims):
        coverage.append({
            "kind": "ambiguous_document_claim",
            "detail": f"Select the applicable claim for {event} under {scenario} before comparing it with proof.",
        })
    claims = [row for row in claims if (*incident_key(row), row["scenario"]) not in ambiguous_claims]
    usable_proofs = []
    for row, proof in proofs:
        claim_key = (*incident_key(row), row["scenario"])
        if claim_key in ambiguous_claims:
            continue
        claim = claim_sources.get(claim_key)
        if not claim:
            coverage.append({
                "kind": "document_proof_without_claim",
                "detail": f"Prepared proof for {row['incident_id']} has no usable observation to compare.",
            })
            continue
        if (
            claim["resolved_path"] == proof["resolved_path"]
            or claim["sha256"] == proof["sha256"]
            or proof.get("independence") != "independent_operational"
            or not has_independent_operational_sources({
                (entry.get("source_owner", ""), entry.get("independence", "")) for entry in (claim, proof)
            })
        ):
            coverage.append({
                "kind": "document_proof_not_independent",
                "detail": f"Obtain an independent operating record for {row['incident_id']} from a different source owner.",
            })
            continue
        usable_proofs.append(row)

    return claims, usable_proofs, coverage, sorted(map(str, source_inputs))


def _ground_observation(
    observation: Any, evidence: dict[str, dict[str, Any]], source_inputs: set[Path], originals: dict[Path, str],
    readings: dict[tuple[Path, str], dict[str, str]], date_format: str,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    if not isinstance(observation, dict):
        raise FinDataError("Supply an observation object.")
    role, scenario = observation.get("role"), observation.get("scenario")
    if role not in ("claim", "proof") or not isinstance(scenario, str) or scenario not in RULES:
        raise FinDataError("Use a claim or proof with an existing operational scenario.")
    if scenario in APPROVAL_SCENARIOS:
        raise FinDataError("For approval decisions, verify the signed approval and use the existing structured review.")
    anchor = observation.get("source")
    if not isinstance(anchor, dict):
        raise FinDataError("Supply the evidence ID, document section, line and exact excerpt.")
    source = evidence.get(str(anchor.get("evidence_id", "")))
    if not source or not str(source.get("source_owner") or "").strip():
        raise FinDataError("Register the original source with an owner before using this observation.")
    path = Path(source["resolved_path"])
    source_inputs.add(path)
    section, line = anchor.get("section", ""), anchor.get("line")
    if not isinstance(section, str) or type(line) is not int or line < 1:
        raise FinDataError("Supply a valid document section and positive line number.")
    if path not in originals:
        expected_hash = source["sha256"]
        if sha256_file(path) != expected_hash:
            raise FinDataError("The original source has changed since it was registered.")
        originals[path] = expected_hash
    key = (path, section)
    if key not in readings:
        readings[key] = read_document_lines(path, section)
    original = normalized_excerpt(readings[key].get(str(line), ""))
    excerpt, literal = anchor.get("excerpt"), anchor.get("value_text")
    if not isinstance(excerpt, str) or not original or normalized_excerpt(excerpt) != original:
        raise FinDataError("The excerpt differs from the cited original line.")
    if not isinstance(literal, str) or not (literal := normalized_excerpt(literal)):
        raise FinDataError("Specify the exact value as it appears in the cited line.")
    boundary = rf"(?<![\w.,+\-]){re.escape(literal)}(?![\w%]|[.,]\d)"
    if not re.search(boundary, original):
        raise FinDataError("The value does not occur as a complete literal in that line.")

    row = {field: observation[field] for field in (
        "entity_id", "incident_type", "incident_id", "function", "flow", "unit", "currency", "decision_date", "proof_date",
    ) if field in observation}
    if not all(incident_key(row)):
        raise FinDataError("Supply the company, event type and exact event identifier.")
    incident_token = rf"(?<![\w-]){re.escape(str(row['incident_id']))}(?![\w-])"
    if not re.search(incident_token, original):
        raise FinDataError("The exact event identifier must appear on the same source line.")
    rule = RULES[scenario]
    incident_reference({**row, "function": row.get("function") or rule.function, "flow": row.get("flow") or rule.flow})
    file_ref = f"{path}#{section}" if section else str(path)
    value = literal
    if rule.comparison != "equal":
        number = parse_decimal(literal)
        if number < 0:
            raise FinDataError("The supported numeric values must be non-negative.")
        value = str(number)
    row.update(scenario=scenario, _source_file=file_ref, _source_row=line, _source_excerpt=original)
    if role == "claim":
        parse_date(row.get("decision_date"), fmt=date_format)
        row["claimed_value"] = value
    else:
        proof_date = str(row.get("proof_date") or "")
        parse_date(proof_date, fmt=date_format)
        date_line = anchor.get("date_line", line)
        if type(date_line) is not int or not re.search(
            rf"(?<!\w){re.escape(proof_date)}(?!\w)", readings[key].get(str(date_line), ""),
        ):
            raise FinDataError("Ground the proof date in the cited document section. Supply date_line when the date is on another line.")
        row.update(supported_value=value, document_ref=f"{file_ref}:{line}")
    return row, source, role
