"""Verify specific procurement, operational and payout questions before a decision."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, NamedTuple

from finmath import (
    skill_reference,
    FinDataError,
    detect_prompt_injection_markers,
    fmt_report_amount,
    make_check_result,
    make_citation,
    parse_date,
    parse_decimal,
)
from incidents import incident_key, incident_reference


class ReviewRule(NamedTuple):
    function: str
    flow: str
    owner_role: str
    comparison: str
    title: str
    evidence: str
    alternative: str


RULES = {name: ReviewRule(**card) for name, card in skill_reference("operating-tests").items()}
if any(rule.comparison not in {"equal", "limit", "benchmark"} for rule in RULES.values()):
    raise ValueError("Invalid comparison in operating-tests.json")
APPROVAL_SCENARIOS = {"lease_authority", "lease_conflict_review", "payroll_eligibility"}


def _compare(rule: ReviewRule, review: dict[str, Any], proof: dict[str, Any]) -> bool | None:
    expected = str(review.get("claimed_value") or "").strip()
    observed = str(proof.get("supported_value") or "").strip()
    if not expected or not observed or not str(proof.get("document_ref") or "").strip():
        return None
    if rule.comparison == "equal":
        return expected == observed
    unit = str(review.get("unit") or "").strip()
    currency = str(review.get("currency") or "").strip().upper()
    if not unit or unit != str(proof.get("unit") or "").strip():
        return None
    if currency != str(proof.get("currency") or "").strip().upper():
        return None
    if rule.function != "Payroll" and (len(currency) != 3 or not currency.isascii() or not currency.isalpha()):
        return None
    billed = parse_decimal(expected, "claimed_value")
    limit = parse_decimal(observed, "supported_value")
    if min(billed, limit) < 0:
        raise FinDataError("Operational review values must be non-negative.")
    return billed <= limit


def _describe_difference(rule: ReviewRule, review: dict[str, Any], proof: dict[str, Any]) -> str:
    claimed, supported = str(review["claimed_value"]).strip(), str(proof["supported_value"]).strip()
    if rule.comparison == "equal":
        return "The proposed or recorded value differs from the supporting record."
    billed, allowed = parse_decimal(claimed), parse_decimal(supported)
    unit = str(review["unit"]).strip()
    currency = str(review.get("currency") or "").strip().upper()
    label = f"{currency} " if currency else ""
    source = "comparable benchmark" if rule.comparison == "benchmark" else "supporting value"
    record = f"Record {review['incident_id']}. " if review.get("_source_excerpt") else ""
    return (
        f"{record}Recorded {label}{fmt_report_amount(billed, currency, grouped=True)} "
        f"versus {label}{fmt_report_amount(allowed, currency, grouped=True)} in the {source}. "
        f"Difference {label}{fmt_report_amount(billed - allowed, currency, grouped=True)} on the same basis ({unit})."
    )


def check_operational_review(
    reviews: list[dict[str, Any]], proof_rows: list[dict[str, Any]], *, as_of: date, date_format: str, allow_empty: bool = False,
) -> dict[str, Any]:
    """Review exact scoped records from independently obtained evidence."""
    if not reviews and not allow_empty:
        raise FinDataError("Operational review requires at least one review row.")
    proofs = defaultdict(list)
    for proof in proof_rows:
        proof_key = incident_key(proof)
        scenario = str(proof.get("scenario") or "").strip()
        if not all(proof_key) or scenario not in RULES:
            raise FinDataError("Operational proof requires a complete incident reference and supported scenario.")
        proof_date = parse_date(proof.get("proof_date"), fmt=date_format)
        if proof_date <= as_of:
            proofs[(*proof_key, scenario)].append(proof)

    findings = []
    cleared = []
    seen = set()
    for review in reviews:
        scenario = str(review.get("scenario") or "").strip()
        if scenario not in RULES:
            raise FinDataError("Operational review requires a supported scenario.")
        rule = RULES[scenario]
        incident = incident_reference({
            **review, "function": review.get("function") or rule.function, "flow": review.get("flow") or rule.flow,
        })
        key = (*incident_key(incident), scenario)
        if key in seen:
            raise FinDataError("Repeated operational review for the same scoped incident and scenario.")
        seen.add(key)
        due = parse_date(review.get("decision_date"), fmt=date_format)
        citations = [make_citation(review, "Proposed commitment, billed use or payout under review")]
        if review.get("_source_excerpt"):
            citations[0]["excerpt"] = review["_source_excerpt"]
        decision = {"as_of": as_of.isoformat(), "due_date": due.isoformat(), "owner_role": rule.owner_role}
        candidates = proofs.get(key, [])
        result = None
        if len(candidates) == 1:
            proof = candidates[0]
            if review.get("_source_file") != proof.get("_source_file"):
                if scenario not in APPROVAL_SCENARIOS or (
                        review.get("claimed_value") == "approved" and proof.get("supported_value") in {"approved", "denied"}):
                    result = _compare(rule, review, proof)
                citation = make_citation(proof, "Independent operational evidence supplied for review")
                if proof.get("_source_excerpt"):
                    citation["excerpt"] = proof["_source_excerpt"]
                citations.append(citation)
        if result is True:
            cleared.append({"check_kind": scenario, "incident": incident, "decision": decision, "citations": citations})
            continue

        status = "insufficient_evidence"
        summary = "Available records do not resolve this decision."
        if review.get("_source_excerpt") and rule.comparison != "equal":
            currency = str(review.get("currency") or "").strip().upper()
            number = fmt_report_amount(parse_decimal(review["claimed_value"]), currency, grouped=True)
            summary = f"For {incident['incident_id']}, the cited source records {currency + ' ' if currency else ''}{number}. {summary}"
        if result is False:
            status = "unexplained_anomaly" if rule.comparison == "benchmark" else "verified_discrepancy"
            summary = _describe_difference(rule, review, candidates[0])
        findings.append({
            "kind": scenario, "title": rule.title, "status": status,
            "evidence_confidence": "low" if result is None else "medium",
            "calculation": summary, "citations": citations,
            "alternative_explanations": [rule.alternative], "missing_evidence": [rule.evidence],
            "incident": incident, "decision": decision,
        })

    return make_check_result(
        check_name="operational-review", parameters={"as_of": as_of.isoformat(), "date_format": date_format},
        input_summary={"reviews": len(reviews), "proof_rows": len(proof_rows)}, findings=findings,
        lookalikes_filtered=[], coverage_limitations=[],
        untrusted_text_warnings=detect_prompt_injection_markers([*reviews, *proof_rows]),
        extra={"cleared_reviews": cleared},
    )
